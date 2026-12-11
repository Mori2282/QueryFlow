mod windows;

use std::fmt;
use std::io::{BufRead, BufReader, Read, Write};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::Mutex;
use std::sync::mpsc::{self, Receiver, RecvTimeoutError, Sender, TryRecvError};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use windows_sys::Win32::System::Threading::{CREATE_NO_WINDOW, CREATE_SUSPENDED};

use self::windows::Job;
use crate::backend::{BackendClient, BackendSession};

const STARTUP_TIMEOUT: Duration = Duration::from_secs(12);
const STOP_TIMEOUT: Duration = Duration::from_secs(3);
const POLL_INTERVAL: Duration = Duration::from_millis(50);
const MAX_STARTUP_FRAME: usize = 256;
const MAX_BOOTSTRAP_FRAME: usize = 2048;
const PROTOCOL_VERSION: u8 = 2;

#[derive(Debug, PartialEq, Eq)]
enum Failure {
    Spawn,
    #[cfg(any(not(debug_assertions), test))]
    MissingBundle,
    ProcessControl,
    Protocol,
    Cancelled,
    BootstrapTimeout,
    HealthTimeout,
    Health,
    Exited,
}

impl fmt::Display for Failure {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        let message = match self {
            Self::Spawn => "could not start the backend executable",
            #[cfg(any(not(debug_assertions), test))]
            Self::MissingBundle => "bundled backend is missing",
            Self::ProcessControl => "could not manage the backend process",
            Self::Protocol => "invalid backend startup handshake",
            Self::Cancelled => "backend startup cancelled",
            Self::BootstrapTimeout => "backend bootstrap timed out",
            Self::HealthTimeout => "backend health check timed out",
            Self::Health => "backend rejected the readiness check",
            Self::Exited => "backend process exited unexpectedly",
        };
        formatter.write_str(message)
    }
}

#[derive(Serialize)]
struct Startup<'a> {
    version: u8,
    token: &'a str,
    data_dir: &'a Path,
    app_version: &'a str,
}

pub(crate) struct StartupOptions {
    pub(crate) data_dir: PathBuf,
    pub(crate) app_version: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct BoundAddress {
    version: u8,
    port: u16,
}

struct Process {
    // Drop the input first if unwinding, then close the job to terminate the process tree.
    control: Option<ChildStdin>,
    job: Job,
    child: Child,
}

impl Process {
    fn spawn(command: &mut Command) -> Result<Self, Failure> {
        let job = Job::new().map_err(|_| Failure::ProcessControl)?;
        let mut child = command
            .creation_flags(CREATE_SUSPENDED | CREATE_NO_WINDOW)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|_| Failure::Spawn)?;
        if job.attach_and_resume(&child).is_err() {
            let _ = child.kill();
            return Err(Failure::ProcessControl);
        }
        Ok(Self {
            control: child.stdin.take(),
            job,
            child,
        })
    }

    fn initialize(
        &mut self,
        token: &str,
        options: &StartupOptions,
        stop: &Receiver<()>,
        deadline: Instant,
    ) -> Result<(u16, BackendClient), Failure> {
        let control = self.control.as_mut().ok_or(Failure::Protocol)?;
        let mut frame = serde_json::to_vec(&Startup {
            version: PROTOCOL_VERSION,
            token,
            data_dir: &options.data_dir,
            app_version: &options.app_version,
        })
        .map_err(|_| Failure::Protocol)?;
        frame.push(b'\n');
        if frame.len() > MAX_BOOTSTRAP_FRAME {
            return Err(Failure::Protocol);
        }
        control.write_all(&frame).map_err(|_| Failure::Protocol)?;

        let stdout = self.child.stdout.take().ok_or(Failure::Protocol)?;
        let (sender, receiver) = mpsc::sync_channel(1);
        thread::Builder::new()
            .name("queryflow-backend-handshake".into())
            .spawn(move || {
                let mut reader = BufReader::new(stdout.take((MAX_STARTUP_FRAME + 1) as u64));
                let mut frame = Vec::new();
                let address = reader
                    .read_until(b'\n', &mut frame)
                    .ok()
                    .filter(|&length| length <= MAX_STARTUP_FRAME && frame.ends_with(b"\n"))
                    .and_then(|_| serde_json::from_slice::<BoundAddress>(&frame).ok())
                    .filter(|address| address.version == PROTOCOL_VERSION && address.port != 0)
                    .map(|address| address.port)
                    .ok_or(Failure::Protocol);
                let _ = sender.send(address);
            })
            .map_err(|_| Failure::ProcessControl)?;

        let port = loop {
            self.check_running()?;
            let remaining = remaining_time(deadline).ok_or(Failure::BootstrapTimeout)?;
            match receiver.recv_timeout(remaining.min(POLL_INTERVAL)) {
                Ok(result) => break result?,
                Err(RecvTimeoutError::Disconnected) => return Err(Failure::Protocol),
                Err(RecvTimeoutError::Timeout) => {
                    if !matches!(stop.try_recv(), Err(TryRecvError::Empty)) {
                        return Err(Failure::Cancelled);
                    }
                }
            }
        };

        let client = BackendClient::new(port, token).map_err(|_| Failure::Health)?;
        loop {
            self.check_running()?;
            let remaining = remaining_time(deadline).ok_or(Failure::HealthTimeout)?;
            match client.health(remaining.min(Duration::from_millis(400))) {
                Ok(()) => return Ok((port, client)),
                Err(error)
                    if matches!(
                        error.code.as_str(),
                        "backend_timeout" | "backend_unavailable"
                    ) => {}
                Err(_) => return Err(Failure::Health),
            }
            let remaining = remaining_time(deadline).ok_or(Failure::HealthTimeout)?;
            if stop.recv_timeout(remaining.min(POLL_INTERVAL)) != Err(RecvTimeoutError::Timeout) {
                return Err(Failure::Cancelled);
            }
        }
    }

    fn check_running(&mut self) -> Result<(), Failure> {
        match self.child.try_wait().map_err(|_| Failure::ProcessControl)? {
            Some(_) => Err(Failure::Exited),
            None => Ok(()),
        }
    }

    fn shutdown(&mut self, timeout: Duration) -> bool {
        self.control.take();
        let deadline = Instant::now() + timeout;
        while let Some(remaining) = remaining_time(deadline) {
            match self.child.try_wait() {
                Ok(Some(status)) => return status.success(),
                Ok(None) => thread::sleep(remaining.min(POLL_INTERVAL)),
                Err(_) => break,
            }
        }
        self.job.terminate();
        false
    }
}

fn remaining_time(deadline: Instant) -> Option<Duration> {
    deadline
        .checked_duration_since(Instant::now())
        .filter(|remaining| !remaining.is_zero())
}

fn session_token() -> Result<String, Failure> {
    let mut bytes = [0; 32];
    getrandom::fill(&mut bytes).map_err(|_| Failure::ProcessControl)?;
    let hex = b"0123456789abcdef";
    let mut token = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        token.push(char::from(hex[(byte >> 4) as usize]));
        token.push(char::from(hex[(byte & 0x0f) as usize]));
    }
    Ok(token)
}

#[cfg(any(debug_assertions, test))]
fn development_python() -> Command {
    let backend = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../backend");
    let mut command = Command::new(backend.join(".venv/Scripts/python.exe"));
    command.current_dir(backend).args(["-E", "-s"]);
    command
}

pub(crate) enum Source {
    #[cfg(debug_assertions)]
    Development,
    #[cfg(any(not(debug_assertions), test))]
    Bundle(PathBuf),
}

impl Source {
    fn command(&self) -> Result<Command, Failure> {
        match self {
            #[cfg(debug_assertions)]
            Self::Development => {
                let mut command = development_python();
                command.args(["-m", "app.sidecar"]);
                Ok(command)
            }
            #[cfg(any(not(debug_assertions), test))]
            Self::Bundle(executable) => {
                if !executable.is_file() {
                    return Err(Failure::MissingBundle);
                }
                let mut command = Command::new(executable);
                // PyInstaller owns its runtime and extraction paths.
                command
                    .env_remove("PYTHONHOME")
                    .env_remove("PYTHONPATH")
                    .env("PYINSTALLER_RESET_ENVIRONMENT", "1");
                Ok(command)
            }
        }
    }
}

pub(crate) struct Runtime {
    stop: Sender<()>,
    worker: Mutex<Option<JoinHandle<()>>>,
}

impl Runtime {
    pub(crate) fn start(
        source: Source,
        options: StartupOptions,
        session: BackendSession,
        on_unavailable: impl FnOnce() + Send + 'static,
    ) -> std::io::Result<Self> {
        let (stop, receiver) = mpsc::channel();
        let worker = thread::Builder::new()
            .name("queryflow-backend".into())
            .spawn(move || {
                let outcome = supervise(&receiver, &source, &options, &session);
                if let Err(failure) = outcome
                    && failure != Failure::Cancelled
                {
                    on_unavailable();
                }
            })?;
        Ok(Self {
            stop,
            worker: Mutex::new(Some(worker)),
        })
    }

    pub(crate) fn shutdown(&self) {
        let _ = self.stop.send(());
        let mut worker = self
            .worker
            .lock()
            .unwrap_or_else(|error| error.into_inner());
        if let Some(worker) = worker.take() {
            let _ = worker.join();
        }
    }
}

impl Drop for Runtime {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn supervise(
    stop: &Receiver<()>,
    source: &Source,
    options: &StartupOptions,
    session: &BackendSession,
) -> Result<(), Failure> {
    let start = Instant::now();
    let (mut process, client) = start_backend(stop, source, options, start + STARTUP_TIMEOUT)
        .inspect_err(|failure| {
            if *failure == Failure::Cancelled {
                return;
            }
            match failure {
                #[cfg(any(not(debug_assertions), test))]
                Failure::MissingBundle => session.set_startup_failure(
                    "backend_unavailable",
                    "The bundled backend is missing. Reinstall QueryFlow.",
                ),
                _ => session.set_startup_failure(
                    "backend_startup_failed",
                    "The local backend could not start.",
                ),
            }
            eprintln!(
                "QueryFlow backend: {failure} ({} ms)",
                start.elapsed().as_millis()
            );
        })?;
    session.set_client(Some(client));
    eprintln!(
        "QueryFlow backend: ready ({} ms)",
        start.elapsed().as_millis()
    );
    while stop.recv_timeout(POLL_INTERVAL) == Err(RecvTimeoutError::Timeout) {
        if let Err(failure) = process.check_running() {
            session.set_client(None);
            eprintln!("QueryFlow backend: {failure}");
            return Err(failure);
        }
    }
    session.set_client(None);
    if process.shutdown(STOP_TIMEOUT) {
        eprintln!("QueryFlow backend: stopped");
    } else {
        eprintln!("QueryFlow backend: shutdown required process cleanup");
    }
    Ok(())
}

fn start_backend(
    stop: &Receiver<()>,
    source: &Source,
    options: &StartupOptions,
    deadline: Instant,
) -> Result<(Process, BackendClient), Failure> {
    let token = session_token()?;
    let mut process = Process::spawn(&mut source.command()?)?;
    match process.initialize(&token, options, stop, deadline) {
        Ok((_, client)) => Ok((process, client)),
        Err(failure) => {
            if failure == Failure::Cancelled {
                process.shutdown(STOP_TIMEOUT);
            }
            Err(failure)
        }
    }
}

#[cfg(test)]
mod tests;
