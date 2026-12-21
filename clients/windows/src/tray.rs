//! The tray icon for a run: a status line in the notification area while the
//! task runs, and a Windows notification for every safety-gate decision.
//!
//! The headless client answers `confirm.request` by itself (the policy is
//! `runner::Args::confirm`); a decision nobody sees teaches nobody, so each
//! one pops a balloon next to the icon. The icon lives exactly as long as the
//! run: [`Tray`] is owned by the event hook, the session drops the hook when
//! the run ends, and `Drop` removes the icon (Windows keeps an icon whose
//! window is gone until the tray refreshes).

/// The balloon for one gate decision: (title, body). The body leads with
/// what the gate asked about, then what this run's policy did with it.
pub fn balloon(summary: &str, approve: bool) -> (String, String) {
    let suffix = if approve {
        " \u{2014} auto-approved (--confirm approve)"
    } else {
        " \u{2014} auto-denied (the default)"
    };
    let room = 255_usize.saturating_sub(suffix.encode_utf16().count());
    (
        "Morpheus safety gate".into(),
        format!("{}{suffix}", truncate_utf16(summary, room)),
    )
}

/// `s` cut to at most `max` UTF-16 code units, never inside a surrogate
/// pair (the tray's strings are fixed-size UTF-16 buffers).
pub fn truncate_utf16(s: &str, max: usize) -> String {
    if s.encode_utf16().count() <= max {
        return s.to_string();
    }
    let mut out = String::new();
    let mut units = 0;
    for c in s.chars() {
        if units + c.len_utf16() > max {
            break;
        }
        out.push(c);
        units += c.len_utf16();
    }
    out
}

#[cfg(windows)]
mod platform {
    use std::sync::mpsc;
    use std::time::Duration;

    use windows::Win32::Foundation::{HINSTANCE, HWND, LPARAM, LRESULT, WPARAM};
    use windows::Win32::System::LibraryLoader::GetModuleHandleW;
    use windows::Win32::System::Threading::GetCurrentThreadId;
    use windows::Win32::UI::Shell::{
        NIF_ICON, NIF_INFO, NIF_MESSAGE, NIF_TIP, NIIF_INFO, NIIF_WARNING, NIM_ADD, NIM_DELETE, NIM_MODIFY,
        NOTIFY_ICON_DATA_FLAGS, NOTIFYICONDATAW, Shell_NotifyIconW,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        CS_HREDRAW, CS_VREDRAW, CreateWindowExW, DefWindowProcW, DestroyIcon, DestroyWindow, DispatchMessageW,
        GetMessageW, HICON, IDI_APPLICATION, IMAGE_ICON, LR_DEFAULTSIZE, LR_LOADFROMFILE, LoadIconW, LoadImageW, MSG,
        PostThreadMessageW, RegisterClassExW, TranslateMessage, WINDOW_EX_STYLE, WM_APP, WM_QUIT, WNDCLASSEXW,
        WS_OVERLAPPED,
    };
    use windows::core::PCWSTR;

    use super::{balloon, truncate_utf16};
    use morpheus_client_core::protocol::BrainEvent;
    use morpheus_client_core::runner::Args;
    use morpheus_client_core::safety::ConfirmPolicy;

    /// One icon per process; the shell keys the tray entry on (hWnd, uID).
    const U_ID: u32 = 1;
    /// What the tray thread sends back: window handle, thread id, icon
    /// handle (raw as `isize`: pointers are not `Send`), and whether the
    /// icon is ours to destroy.
    type Handles = Result<(isize, u32, isize, bool), String>;
    /// What the shell sends back (clicks, hovers): owned by the tray window,
    /// handled as a plain message and otherwise ignored.
    const CALLBACK_MSG: u32 = WM_APP + 1;

    pub struct Tray {
        hwnd: HWND,
        /// The tray thread: owns the window, pumped until `Drop` says quit.
        thread: u32,
        icon: HICON,
        /// Whether the icon came from `morpheus-icon.ico` (ours to destroy)
        /// or is the shell's shared application icon.
        owned_icon: bool,
        approve: bool,
    }

    impl Tray {
        /// The tray for this run: None without `--text` (a bare connection
        /// check shows nothing) and None when the notification area refused
        /// an icon — the tray is a nicety and never fails a run.
        pub fn for_run(a: &Args) -> Option<Tray> {
            // A bare connection check shows nothing.
            a.text.as_ref()?;
            Tray::start(a.confirm == ConfirmPolicy::Approve).ok()
        }

        /// The event hook for `RunHooks`: the linked state as a tooltip, and
        /// every gate decision as a balloon (its wording is this run's own
        /// policy — the reply itself is the session's).
        pub fn hook(self) -> Box<dyn Fn(&BrainEvent)> {
            let approve = self.approve;
            Box::new(move |event| match event {
                BrainEvent::SessionCreated(_) => self.set_tip("Morpheus \u{2014} linked to the brain"),
                BrainEvent::ConfirmRequest(r) => {
                    let (title, body) = balloon(&r.summary, approve);
                    self.balloon(&title, &body, !approve);
                }
                _ => {}
            })
        }

        fn start(approve: bool) -> Result<Tray, String> {
            // Raw handles cross the channel as isize: `HWND` and `HICON` are
            // pointers, and pointers are not `Send`.
            let (tx, rx) = mpsc::channel::<Handles>();
            std::thread::Builder::new()
                .name("morpheus-tray".into())
                .spawn(move || tray_window(&tx))
                .map_err(|e| e.to_string())?;
            let (hwnd, thread, icon, owned_icon) = rx
                .recv_timeout(Duration::from_secs(2))
                .map_err(|_| "the tray window did not open".to_string())??;
            Ok(Tray {
                hwnd: HWND(hwnd as *mut _),
                thread,
                icon: HICON(icon as *mut _),
                owned_icon,
                approve,
            })
        }

        /// The base structure for a `Shell_NotifyIconW` call; `uFlags` says
        /// which of the union's fields are filled in.
        fn base(&self, flags: NOTIFY_ICON_DATA_FLAGS) -> NOTIFYICONDATAW {
            NOTIFYICONDATAW {
                cbSize: std::mem::size_of::<NOTIFYICONDATAW>() as u32,
                hWnd: self.hwnd,
                uID: U_ID,
                uFlags: flags,
                ..Default::default()
            }
        }

        fn set_tip(&self, tip: &str) {
            let mut nid = self.base(NIF_TIP);
            let tip = truncate_utf16(tip, nid.szTip.len() - 1);
            copy_wide(&mut nid.szTip, &tip);
            unsafe {
                let _ = Shell_NotifyIconW(NIM_MODIFY, &nid);
            };
        }

        /// One balloon: the gate's summary, then what the policy did. A
        /// denial warns (NIIF_WARNING); an approval is plain information.
        fn balloon(&self, title: &str, body: &str, warn: bool) {
            let mut nid = self.base(NIF_INFO);
            let title = truncate_utf16(title, nid.szInfoTitle.len() - 1);
            let body = truncate_utf16(body, nid.szInfo.len() - 1);
            copy_wide(&mut nid.szInfoTitle, &title);
            copy_wide(&mut nid.szInfo, &body);
            nid.dwInfoFlags = if warn { NIIF_WARNING } else { NIIF_INFO };
            nid.hBalloonIcon = self.icon;
            unsafe {
                let _ = Shell_NotifyIconW(NIM_MODIFY, &nid);
            };
        }
    }

    impl Drop for Tray {
        fn drop(&mut self) {
            // Remove the icon first (from any thread; the shell keys it on
            // hWnd), then let the tray thread leave its message loop: an icon
            // whose window outlives the process stays in the tray as a ghost.
            let nid = self.base(NOTIFY_ICON_DATA_FLAGS(0));
            unsafe {
                let _ = Shell_NotifyIconW(NIM_DELETE, &nid);
            };
            unsafe {
                let _ = PostThreadMessageW(self.thread, WM_QUIT, WPARAM(0), LPARAM(0));
            };
            if self.owned_icon {
                unsafe {
                    let _ = DestroyIcon(self.icon);
                };
            }
        }
    }

    /// The tray thread: open a hidden window for the shell to talk to, add
    /// the icon, hand the handles over, then pump messages until `Drop`
    /// posts `WM_QUIT`. Any failure goes back as `Err` (the run continues
    /// without a tray).
    fn tray_window(tx: &mpsc::Sender<Handles>) {
        // A failure before the icon exists needs no cleanup: the window dies
        // with this thread and the icon was never added. A receiver that
        // gave up (the run's two-second wait) means the same at every point
        // where the icon does not exist yet; the added-icon case below
        // removes the icon itself.
        let send = |r: Handles| {
            let _ = tx.send(r);
        };
        let hinstance: HINSTANCE = match unsafe { GetModuleHandleW(None) } {
            Ok(h) => h.into(),
            Err(e) => {
                send(Err(e.to_string()));
                return;
            }
        };
        let class: Vec<u16> = "MorpheusTray".encode_utf16().chain(std::iter::once(0)).collect();
        let title: Vec<u16> = "Morpheus".encode_utf16().chain(std::iter::once(0)).collect();
        let (icon, owned_icon) = load_icon();
        let wc = WNDCLASSEXW {
            cbSize: std::mem::size_of::<WNDCLASSEXW>() as u32,
            style: CS_HREDRAW | CS_VREDRAW,
            lpfnWndProc: Some(wnd_proc),
            hInstance: hinstance,
            hIcon: icon,
            hIconSm: icon,
            lpszClassName: PCWSTR(class.as_ptr()),
            ..Default::default()
        };
        // A second run in one process would find the class already there;
        // the same window procedure would answer for it.
        unsafe {
            let _ = RegisterClassExW(&wc);
        };
        let hwnd = match unsafe {
            CreateWindowExW(
                WINDOW_EX_STYLE(0),
                PCWSTR(class.as_ptr()),
                PCWSTR(title.as_ptr()),
                WS_OVERLAPPED,
                0,
                0,
                0,
                0,
                None,
                None,
                Some(hinstance),
                None,
            )
        } {
            Ok(h) => h,
            Err(e) => {
                if owned_icon {
                    unsafe {
                        let _ = DestroyIcon(icon);
                    };
                }
                send(Err(e.to_string()));
                return;
            }
        };
        let mut nid = NOTIFYICONDATAW {
            cbSize: std::mem::size_of::<NOTIFYICONDATAW>() as u32,
            hWnd: hwnd,
            uID: U_ID,
            uFlags: NIF_ICON | NIF_TIP | NIF_MESSAGE,
            uCallbackMessage: CALLBACK_MSG,
            hIcon: icon,
            ..Default::default()
        };
        copy_wide(&mut nid.szTip, "Morpheus");
        if unsafe { !Shell_NotifyIconW(NIM_ADD, &nid).as_bool() } {
            if owned_icon {
                unsafe {
                    let _ = DestroyIcon(icon);
                };
            }
            send(Err("the notification area refused the icon".into()));
            return;
        }
        let thread = unsafe { GetCurrentThreadId() };
        if tx
            .send(Ok((hwnd.0 as isize, thread, icon.0 as isize, owned_icon)))
            .is_err()
        {
            let nid = NOTIFYICONDATAW {
                cbSize: std::mem::size_of::<NOTIFYICONDATAW>() as u32,
                hWnd: hwnd,
                uID: U_ID,
                ..Default::default()
            };
            unsafe {
                let _ = Shell_NotifyIconW(NIM_DELETE, &nid);
            };
            if owned_icon {
                unsafe {
                    let _ = DestroyIcon(icon);
                };
            }
            return;
        }
        let mut msg = MSG::default();
        while unsafe { GetMessageW(&mut msg, None, 0, 0) }.0 > 0 {
            unsafe {
                let _ = TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
        }
        let _ = unsafe { DestroyWindow(hwnd) };
    }

    /// The shell's callbacks arrive here; the tray needs no behaviour of
    /// its own (no menu, no click actions), so everything is the default.
    unsafe extern "system" fn wnd_proc(hwnd: HWND, msg: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
        unsafe { DefWindowProcW(hwnd, msg, wparam, lparam) }
    }

    /// The packaged icon next to the exe or in the repo's assets (a dev
    /// run); the shell's own application icon when neither is there.
    fn load_icon() -> (HICON, bool) {
        let mut candidates = Vec::new();
        if let Ok(exe) = std::env::current_exe()
            && let Some(dir) = exe.parent()
        {
            candidates.push(dir.join("morpheus-icon.ico"));
        }
        if let Ok(cwd) = std::env::current_dir() {
            candidates.push(cwd.join("assets").join("morpheus-icon.ico"));
            candidates.push(cwd.join("morpheus-icon.ico"));
        }
        for path in candidates {
            let wide: Vec<u16> = path
                .to_string_lossy()
                .encode_utf16()
                .chain(std::iter::once(0))
                .collect();
            let loaded = unsafe {
                LoadImageW(
                    None,
                    PCWSTR(wide.as_ptr()),
                    IMAGE_ICON,
                    0,
                    0,
                    LR_LOADFROMFILE | LR_DEFAULTSIZE,
                )
            };
            if let Ok(handle) = loaded {
                return (HICON(handle.0), true);
            }
        }
        let shared = unsafe { LoadIconW(None, IDI_APPLICATION).unwrap_or_default() };
        (shared, false)
    }

    /// `s` into a fixed UTF-16 buffer, zero-padded to the end.
    fn copy_wide(dst: &mut [u16], s: &str) {
        dst.fill(0);
        for (slot, unit) in dst.iter_mut().zip(s.encode_utf16()) {
            *slot = unit;
        }
    }
}

#[cfg(not(windows))]
mod platform {
    use morpheus_client_core::protocol::BrainEvent;
    use morpheus_client_core::runner::Args;

    /// No notification area outside Windows: the Linux client is a
    /// different crate, and this one only ever builds its tray on Windows.
    pub struct Tray;

    impl Tray {
        pub fn for_run(_a: &Args) -> Option<Tray> {
            None
        }

        pub fn hook(self) -> Box<dyn Fn(&BrainEvent)> {
            Box::new(|_| {})
        }
    }
}

pub use platform::Tray;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_balloons_body_says_what_the_gate_asked_and_what_the_policy_did() {
        let (title, body) = balloon("delete 3 files", false);
        assert_eq!(title, "Morpheus safety gate");
        assert_eq!(body, "delete 3 files \u{2014} auto-denied (the default)");
        let (_, approved) = balloon("delete 3 files", true);
        assert_eq!(approved, "delete 3 files \u{2014} auto-approved (--confirm approve)");
    }

    #[test]
    fn a_long_summary_is_cut_to_what_a_balloon_shows_and_keeps_the_decision() {
        let long = "x".repeat(600);
        let (_, body) = balloon(&long, false);
        assert!(
            body.encode_utf16().count() <= 255,
            "{} units",
            body.encode_utf16().count()
        );
        assert!(body.ends_with("auto-denied (the default)"), "{body}");
    }

    #[test]
    fn truncation_counts_utf16_units_and_never_splits_a_character() {
        assert_eq!(truncate_utf16("hello", 10), "hello");
        assert_eq!(truncate_utf16("hello", 3), "hel");
        // An emoji is two UTF-16 units and one character: it either fits
        // whole or the cut happens before it.
        assert_eq!(truncate_utf16("a\u{1F600}b", 3), "a\u{1F600}");
        assert_eq!(truncate_utf16("a\u{1F600}b", 1), "a");
        assert_eq!(truncate_utf16("\u{1F600}", 1), "");
    }
}
