use super::*;
use reqwest::blocking::Client;

struct TestStorage(StartupOptions);

impl TestStorage {
    fn new() -> Self {
        Self(StartupOptions {
            data_dir: std::env::temp_dir()
                .join(format!("queryflow-rust-test-{}", uuid::Uuid::new_v4())),
            app_version: "0.1.0".into(),
        })
    }
}

impl Drop for TestStorage {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0.data_dir);
    }
}

#[test]
fn python_binds_a_private_port_and_stops_cleanly() {
    let (_stop, receiver) = mpsc::channel();
    let first_storage = TestStorage::new();
    let second_storage = TestStorage::new();
    let token = session_token().unwrap();
    let mut first = Process::spawn(development_python().args(["-m", "app.sidecar"])).unwrap();
    let (port, _) = first
        .initialize(
            &token,
            &first_storage.0,
            &receiver,
            Instant::now() + STARTUP_TIMEOUT,
        )
        .unwrap();
    let mut second = Process::spawn(development_python().args(["-m", "app.sidecar"])).unwrap();
    let (second_port, _) = second
        .initialize(
            &session_token().unwrap(),
            &second_storage.0,
            &receiver,
            Instant::now() + STARTUP_TIMEOUT,
        )
        .unwrap();
    assert_ne!(port, second_port);
    let client = Client::builder()
        .no_proxy()
        .timeout(Duration::from_secs(2))
        .build()
        .unwrap();
    assert_eq!(
        client
            .get(format!("http://127.0.0.1:{port}/health"))
            .bearer_auth("invalid")
            .send()
            .unwrap()
            .status(),
        reqwest::StatusCode::UNAUTHORIZED
    );
    assert!(first.shutdown(STOP_TIMEOUT));
    assert!(second.shutdown(STOP_TIMEOUT));
    assert!(first.child.try_wait().unwrap().unwrap().success());
    assert!(second.child.try_wait().unwrap().unwrap().success());
}

#[test]
fn stalled_python_times_out_and_is_terminated() {
    let (_stop, receiver) = mpsc::channel();
    let storage = TestStorage::new();
    let mut process =
        Process::spawn(development_python().args(["-c", "import time; time.sleep(60)"])).unwrap();
    assert!(matches!(
        process.initialize(
            &session_token().unwrap(),
            &storage.0,
            &receiver,
            Instant::now() + Duration::from_millis(300),
        ),
        Err(Failure::BootstrapTimeout)
    ));
    assert!(!process.shutdown(Duration::from_millis(100)));
    assert!(!process.child.wait().unwrap().success());
}

#[test]
fn bootstrap_without_http_response_reports_health_timeout() {
    let (_stop, receiver) = mpsc::channel();
    let storage = TestStorage::new();
    let script = "import json, socket, sys, time\n\
                  sys.stdin.readline()\n\
                  listener = socket.create_server(('127.0.0.1', 0))\n\
                  print(json.dumps({'version': 2, 'port': listener.getsockname()[1]}), flush=True)\n\
                  time.sleep(60)";
    let mut process = Process::spawn(development_python().args(["-c", script])).unwrap();
    let result = process.initialize(
        &session_token().unwrap(),
        &storage.0,
        &receiver,
        Instant::now() + Duration::from_secs(2),
    );
    assert!(matches!(result, Err(Failure::HealthTimeout)));
}

#[test]
fn unavailable_interpreter_is_reported() {
    assert!(matches!(
        Process::spawn(&mut Command::new("queryflow-nonexistent-python.exe")),
        Err(Failure::Spawn)
    ));
}

#[test]
fn supervisor_detects_child_crash_before_readiness() {
    let (_stop, receiver) = mpsc::channel();
    let storage = TestStorage::new();
    let mut process = Process::spawn(
        development_python().args(["-c", "import os, sys; sys.stdin.readline(); os._exit(42)"]),
    )
    .unwrap();
    let failure = process
        .initialize(
            &session_token().unwrap(),
            &storage.0,
            &receiver,
            Instant::now() + STARTUP_TIMEOUT,
        )
        .err()
        .unwrap();
    // EOF can be observed just before the Windows process exit status changes.
    assert!(matches!(failure, Failure::Exited | Failure::Protocol));
    assert_eq!(process.child.wait().unwrap().code(), Some(42));
    assert_eq!(process.check_running(), Err(Failure::Exited));
}

#[test]
fn running_health_server_disappears_when_its_job_is_terminated() {
    let (_stop, receiver) = mpsc::channel();
    let storage = TestStorage::new();
    let mut process = Process::spawn(development_python().args(["-m", "app.sidecar"])).unwrap();
    process
        .initialize(
            &session_token().unwrap(),
            &storage.0,
            &receiver,
            Instant::now() + STARTUP_TIMEOUT,
        )
        .unwrap();
    process.job.terminate();
    assert!(!process.child.wait().unwrap().success());
    assert_eq!(process.check_running(), Err(Failure::Exited));
}

#[test]
fn missing_bundle_is_reported_without_python_fallback() {
    let storage = TestStorage::new();
    let source = Source::Bundle(storage.0.data_dir.join("missing.exe"));
    assert!(matches!(source.command(), Err(Failure::MissingBundle)));
}

fn wait_for_empty_job(process: &Process) {
    let limit = Instant::now() + Duration::from_secs(5);
    while process.job.active_processes().unwrap() != 0 {
        assert!(Instant::now() < limit, "sidecar job remains active");
        thread::sleep(POLL_INTERVAL);
    }
}

#[test]
#[ignore = "requires QUERYFLOW_PACKAGED_TEST_EXE, supplied by scripts/build-windows.ps1"]
fn packaged_sidecar_preserves_protocol_and_owns_the_process_tree() {
    let (_stop, receiver) = mpsc::channel();
    let storage = TestStorage::new();
    let root = storage.0.data_dir.join("Каталог с пробелами");
    std::fs::create_dir_all(&root).unwrap();
    let executable = root.join("queryflow-backend.exe");
    std::fs::copy(
        std::env::var_os("QUERYFLOW_PACKAGED_TEST_EXE").unwrap(),
        &executable,
    )
    .unwrap();
    let source = Source::Bundle(executable);
    let options = StartupOptions {
        data_dir: root.join("Данные профиля"),
        app_version: "0.1.0".into(),
    };
    let client = Client::builder()
        .no_proxy()
        .timeout(Duration::from_secs(3))
        .build()
        .unwrap();
    for (run, previous_theme) in [(1, "system"), (2, "dark")] {
        let token = session_token().unwrap();
        let mut command = source.command().unwrap();
        command.current_dir(&root).env(
            "PATH",
            std::env::var_os("SystemRoot")
                .map(PathBuf::from)
                .unwrap()
                .join("System32"),
        );
        let start = Instant::now();
        let mut process = Process::spawn(&mut command).unwrap();
        let (port, _) = process
            .initialize(&token, &options, &receiver, start + STARTUP_TIMEOUT)
            .unwrap_or_else(|error| panic!("Packaged backend did not become ready: {error}"));
        println!(
            "packaged launch {run}: {:.3} s",
            start.elapsed().as_secs_f64()
        );
        assert!(
            process.job.active_processes().unwrap() >= 2,
            "onefile child must be in the job"
        );
        let base = format!("http://127.0.0.1:{port}");
        assert_eq!(
            client
                .get(format!("{base}/health"))
                .send()
                .unwrap()
                .status(),
            reqwest::StatusCode::UNAUTHORIZED
        );
        let read = |endpoint: &str| {
            client
                .get(format!("{base}{endpoint}"))
                .bearer_auth(&token)
                .send()
                .unwrap()
                .error_for_status()
                .unwrap()
                .json::<serde_json::Value>()
                .unwrap()
        };
        assert_eq!(read("/api/v1/system/info")["storage"], "ready");
        let previous = read("/api/v1/settings");
        assert_eq!(previous["theme"], previous_theme);
        assert_eq!(previous["locale"], "ru");
        if run == 1 {
            let result: serde_json::Value = client
                .patch(format!("{base}/api/v1/settings"))
                .bearer_auth(&token)
                .json(&serde_json::json!({"theme":"dark"}))
                .send()
                .unwrap()
                .error_for_status()
                .unwrap()
                .json()
                .unwrap();
            assert_eq!(
                result,
                serde_json::json!({"theme":"dark","locale":"ru","onboarding_completed":false})
            );
            assert!(process.shutdown(STOP_TIMEOUT));
        } else {
            // Exercise the forced cleanup branch even when this test backend is responsive.
            assert!(!process.shutdown(Duration::ZERO));
        }
        wait_for_empty_job(&process);
    }
    let corrupt = root.join("malformed-data");
    std::fs::create_dir(&corrupt).unwrap();
    let corrupt_db = corrupt.join("queryflow.sqlite3");
    std::fs::write(&corrupt_db, b"preserve me").unwrap();
    for data_dir in [corrupt, corrupt_db.clone()] {
        let options = StartupOptions {
            data_dir,
            app_version: "0.1.0".into(),
        };
        let token = session_token().unwrap();
        let mut process = Process::spawn(&mut source.command().unwrap()).unwrap();
        let (port, _) = process
            .initialize(
                &token,
                &options,
                &receiver,
                Instant::now() + STARTUP_TIMEOUT,
            )
            .ok()
            .expect("health stays available when storage is invalid");
        let status = client
            .get(format!("http://127.0.0.1:{port}/api/v1/settings"))
            .bearer_auth(token)
            .send()
            .unwrap()
            .status();
        assert_eq!(status, reqwest::StatusCode::SERVICE_UNAVAILABLE);
        assert!(process.shutdown(STOP_TIMEOUT));
        wait_for_empty_job(&process);
    }
    assert_eq!(std::fs::read(corrupt_db).unwrap(), b"preserve me");
    let mut invalid = Process::spawn(&mut source.command().unwrap()).unwrap();
    invalid
        .control
        .as_mut()
        .unwrap()
        .write_all(b"{bad bootstrap}\n")
        .unwrap();
    invalid.control.take();
    wait_for_empty_job(&invalid);
    assert_eq!(invalid.child.try_wait().unwrap().unwrap().code(), Some(1));
    let mut output = Vec::new();
    invalid
        .child
        .stdout
        .take()
        .unwrap()
        .read_to_end(&mut output)
        .unwrap();
    assert!(output.is_empty(), "invalid bootstrap must not be echoed");
}
