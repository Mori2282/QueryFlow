use tauri::{PhysicalPosition, PhysicalSize, WebviewWindow};
use tauri_plugin_window_state::{StateFlags, WindowExt};

pub(crate) const PERSISTED_STATE: StateFlags = StateFlags::SIZE
    .union(StateFlags::POSITION)
    .union(StateFlags::MAXIMIZED);

pub(crate) fn set_app_id(identifier: &str) {
    let app_id: Vec<u16> = identifier.encode_utf16().chain([0]).collect();
    // Explorer uses the same identifier on both shortcuts. Set it before any window exists.
    let result = unsafe {
        windows_sys::Win32::UI::Shell::SetCurrentProcessExplicitAppUserModelID(app_id.as_ptr())
    };
    if result < 0 {
        eprintln!("QueryFlow could not assign its Windows taskbar identity");
    }
}

pub(crate) fn restore(window: &WebviewWindow) -> tauri::Result<()> {
    window.restore_state(PERSISTED_STATE)?;
    if window.is_maximized()? {
        return Ok(());
    }

    let monitor = match window.current_monitor()? {
        Some(monitor) => Some(monitor),
        None => window.primary_monitor()?,
    };
    let Some(monitor) = monitor else {
        return Ok(());
    };
    let area = monitor.work_area();
    let outer = window.outer_size()?;
    if outer.width > area.size.width || outer.height > area.size.height {
        let inner = window.inner_size()?;
        // Convert the work area to client dimensions. The configured minimum
        // still governs a display smaller than the minimum supported layout.
        let frame_width = outer.width.saturating_sub(inner.width);
        let frame_height = outer.height.saturating_sub(inner.height);
        window.set_size(PhysicalSize::new(
            inner
                .width
                .min(area.size.width.saturating_sub(frame_width).max(1)),
            inner
                .height
                .min(area.size.height.saturating_sub(frame_height).max(1)),
        ))?;
    }
    let size = window.outer_size()?;
    let saved = window.outer_position()?;
    let position = PhysicalPosition::new(
        clamp_axis(saved.x, area.position.x, area.size.width, size.width),
        clamp_axis(saved.y, area.position.y, area.size.height, size.height),
    );
    if saved != position {
        window.set_position(position)?;
    }
    Ok(())
}

fn clamp_axis(saved: i32, origin: i32, available: u32, length: u32) -> i32 {
    let last = origin.saturating_add(available.saturating_sub(length).min(i32::MAX as u32) as i32);
    saved.clamp(origin, last)
}

#[cfg(test)]
mod tests {
    use super::clamp_axis;

    #[test]
    fn clamps_geometry_to_current_work_area() {
        assert_eq!(clamp_axis(50000, 0, 1920, 1100), 820);
        assert_eq!(clamp_axis(-2000, -1920, 1920, 1100), -1920);
        assert_eq!(clamp_axis(200, 0, 900, 1024), 0);
        assert_eq!(clamp_axis(50, 0, 1920, 1100), 50);
    }
}
