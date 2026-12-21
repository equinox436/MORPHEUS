//! A visual check for the tray: opens the icon, fires one safety-gate
//! balloon (exactly what a run's event hook does) and stays for 15 seconds
//! so a screenshot can catch it. `cargo run -p morpheus-windows --example
//! traycheck`.
use std::time::Duration;

use morpheus_client_core::protocol::{BrainEvent, ConfirmRequest};
use morpheus_client_core::runner;

fn main() {
    let args: Vec<String> = ["--text", "traycheck"].iter().map(|s| s.to_string()).collect();
    let a = runner::parse_args(&args).expect("args");
    let Some(tray) = morpheus_windows::tray::Tray::for_run(&a) else {
        println!("TRAY=none (the notification area refused an icon)");
        return;
    };
    println!("TRAY=added");
    let hook = tray.hook();
    hook(&BrainEvent::ConfirmRequest(ConfirmRequest {
        confirm_id: "k_check".into(),
        cmd_id: None,
        summary: "delete 3 files".into(),
        countdown_s: 60.0,
    }));
    println!("BALLOON=sent (auto-denied, the default policy)");
    std::thread::sleep(Duration::from_secs(15));
    println!("done");
}
