use super::service::Api;
use std::sync::{
    Arc,
    atomic::{AtomicBool, AtomicU8, Ordering},
};
use std::time::Duration;

#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
pub(super) enum Scope {
    Progress,
    Tts,
    Full,
}

pub(super) struct Subscription {
    pub(super) slug: String,
    stop: Arc<AtomicBool>,
    refresh: Arc<AtomicU8>,
}

impl Subscription {
    pub(super) fn start(api: Api, ctx: egui::Context, slug: String) -> Self {
        let stop = Arc::new(AtomicBool::new(false));
        let refresh = Arc::new(AtomicU8::new(0));
        let worker_stop = stop.clone();
        let worker_refresh = refresh.clone();
        let route = format!("/api/projects/{slug}/events");
        std::thread::spawn(move || {
            let mut after = None;
            let mut retry = 2;
            while !worker_stop.load(Ordering::Relaxed) {
                let connected = api.events(&route, after, |line| {
                    if worker_stop.load(Ordering::Relaxed) {
                        return false;
                    }
                    if let Some(id) = line.strip_prefix("id: ").and_then(|id| id.parse::<u64>().ok()) {
                        after = Some(id);
                    }
                    if let Some(data) = line.strip_prefix("data: ")
                        && let Ok(event) = serde_json::from_str::<serde_json::Value>(data)
                        && let Some(kind) = event["type"].as_str()
                    {
                        let scope = if kind == "job.progress" { 1 } else { 2 };
                        worker_refresh.fetch_max(scope, Ordering::Relaxed);
                        ctx.request_repaint();
                    }
                    true
                });
                if !connected {
                    // A restarted service may have reset its event IDs. Request
                    // a full snapshot before using a new stream as a hint.
                    after = None;
                }
                for _ in 0..retry * 4 {
                    if worker_stop.load(Ordering::Relaxed) {
                        return;
                    }
                    std::thread::sleep(Duration::from_millis(250));
                }
                worker_refresh.store(2, Ordering::Relaxed);
                ctx.request_repaint();
                retry = if connected { 2 } else { (retry * 2).min(30) };
            }
        });
        Self { slug, stop, refresh }
    }

    pub(super) fn take(&self) -> Option<Scope> {
        match self.refresh.swap(0, Ordering::Relaxed) {
            1 => Some(Scope::Progress),
            2 => Some(Scope::Full),
            _ => None,
        }
    }
}

impl Drop for Subscription {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
    }
}
