use serde_json::Value;
use std::{
    io::{BufRead, BufReader},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::mpsc,
    thread,
    time::Duration,
};

pub fn root() -> PathBuf {
    let exe = std::env::current_exe().unwrap_or_default();
    exe.ancestors()
        .find(|path| path.join("scripts/backend.py").is_file())
        .map(ToOwned::to_owned)
        .unwrap_or_else(|| PathBuf::from(concat!(env!("CARGO_MANIFEST_DIR"), "/../..")))
}

pub fn data_root() -> PathBuf {
    static DATA_ROOT: std::sync::OnceLock<PathBuf> = std::sync::OnceLock::new();
    DATA_ROOT.get_or_init(resolve_data_root).clone()
}

fn resolve_data_root() -> PathBuf {
    if let Some(path) = std::env::var_os("DUBFORGE_STUDIO_DATA") {
        let path = PathBuf::from(path);
        return std::path::absolute(&path).unwrap_or(path);
    }
    let package = root();
    if package.join("dubforge-alpha.txt").is_file() {
        let portable = package.join("data");
        if std::fs::create_dir_all(&portable).is_ok() && tempfile::NamedTempFile::new_in(&portable).is_ok() {
            return portable;
        }
        if let Some(local) = std::env::var_os("LOCALAPPDATA") {
            return PathBuf::from(local).join("DubForge Studio");
        }
    }
    package.join("data")
}

pub fn model_storage() -> PathBuf {
    let data = data_root();
    if let Some(directory) = std::fs::read(data.join("model-storage.json")).ok()
        .and_then(|raw| serde_json::from_slice::<Value>(&raw).ok())
        .and_then(|settings| settings["directory"].as_str().map(PathBuf::from))
        .filter(|path| path.is_absolute())
    {
        return directory;
    }
    let package = root();
    if package.join("dubforge-alpha.txt").is_file() { data.join("models") } else { package.join("models") }
}

pub fn hidden(program: impl AsRef<std::ffi::OsStr>) -> Command {
    let mut command = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000);
    }
    command
}

pub struct Server {
    child: Child,
    temp: tempfile::TempDir,
}

impl Server {
    pub fn start() -> Result<(Self, String), String> {
        let root = root();
        let local = root.join(if cfg!(windows) { ".venv/Scripts/python.exe" } else { ".venv/bin/python" });
        let python = std::env::var_os("DUBFORGE_PYTHON")
            .map(PathBuf::from)
            .or_else(|| local.is_file().then_some(local))
            .unwrap_or_else(|| PathBuf::from(if cfg!(windows) { "python.exe" } else { "python3" }));
        let temp = tempfile::tempdir().map_err(|e| e.to_string())?;
        let ready = temp.path().join("port");
        let data = data_root();
        std::fs::create_dir_all(&data).map_err(|e| format!("Cannot create {}: {e}", data.display()))?;
        let log_path = data.join("backend.log");
        let log = std::fs::OpenOptions::new().create(true).append(true).open(&log_path).map_err(|e| format!("Cannot open {}: {e}", log_path.display()))?;
        let child = hidden(&python)
            .arg(root.join("scripts/backend.py"))
            .arg(&ready)
            .arg(&data)
            .arg(std::process::id().to_string())
            .env("DUBFORGE_STUDIO_DATA", &data)
            .stdout(Stdio::null())
            .stderr(log)
            .spawn()
            .map_err(|e| format!("Cannot start {}: {e}", python.display()))?;
        let mut server = Self { child, temp };
        for _ in 0..150 {
            if let Ok(port) = std::fs::read_to_string(&ready)
                && let Ok(port) = port.parse::<u16>()
            {
                let base = format!("http://127.0.0.1:{port}");
                if Api::new(&base).get("/api/health").is_ok() {
                    return Ok((server, base));
                }
            }
            if let Ok(message) = std::fs::read_to_string(server.temp.path().join("startup-error")) {
                return Err(message);
            }
            if server.child.try_wait().ok().flatten().is_some() {
                break;
            }
            thread::sleep(Duration::from_millis(100));
        }
        if let Ok(message) = std::fs::read_to_string(server.temp.path().join("startup-error")) {
            return Err(message);
        }
        Err(format!("Local backend did not start with {}. Check Python 3.11+ and the backend requirements, then Reconnect. Log: {}.",
                    python.display(), log_path.display()))
    }
}

impl Drop for Server {
    fn drop(&mut self) {
        let _ = std::fs::write(self.temp.path().join("stop"), b"");
        for _ in 0..20 {
            if self.child.try_wait().ok().flatten().is_some() {
                return;
            }
            thread::sleep(Duration::from_millis(75));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[derive(Clone)]
pub struct Api {
    base: String,
    agent: ureq::Agent,
    /// Set when the backend was started with `FORGE_TOKEN`; every request then
    /// carries `Authorization: Bearer …`. Without it the backend is open on
    /// loopback only, which is why the header is optional rather than required.
    token: Option<String>,
}
impl Api {
    pub fn new(base: &str) -> Self {
        let agent = ureq::Agent::config_builder().proxy(None).timeout_global(Some(Duration::from_secs(30))).http_status_as_error(false).build().new_agent();
        let token = std::env::var("FORGE_TOKEN").ok().map(|v| v.trim().to_owned()).filter(|v| !v.is_empty());
        Self { base: base.into(), agent, token }
    }
    pub fn url(&self, route: &str) -> String {
        format!("{}{route}", self.base)
    }
    fn auth(&self, request: ureq::RequestBuilder<ureq::typestate::WithoutBody>) -> ureq::RequestBuilder<ureq::typestate::WithoutBody> {
        match &self.token {
            Some(token) => request.header("Authorization", format!("Bearer {token}")),
            None => request,
        }
    }
    pub fn get(&self, route: &str) -> Result<Value, String> {
        Self::decode(self.auth(self.agent.get(self.url(route))).call())
    }
    pub fn delete(&self, route: &str) -> Result<Value, String> {
        Self::decode(self.auth(self.agent.delete(self.url(route))).call())
    }
    pub fn events(&self, route: &str, after: Option<u64>, mut on_line: impl FnMut(&str) -> bool) -> bool {
        // A finite connection bounds how long a dead backend can hold this worker.
        // The server sends a heartbeat every 15 seconds, including while idle.
        let agent = ureq::Agent::config_builder().proxy(None).timeout_global(Some(Duration::from_secs(120))).build().new_agent();
        let mut request = self.auth(agent.get(self.url(route))).header("Accept", "text/event-stream");
        if let Some(id) = after {
            request = request.header("Last-Event-ID", id.to_string());
        }
        let Ok(mut response) = request.call() else { return false };
        for line in BufReader::new(response.body_mut().as_reader()).lines() {
            let Ok(line) = line else { break };
            if !on_line(&line) { break; }
        }
        true
    }
    pub fn send(&self, method: &str, route: &str, body: Value) -> Result<Value, String> {
        if method == "DELETE" {
            return self.delete(route);
        }
        let url = self.url(route);
        let request = if method == "PUT" { self.agent.put(url) } else { self.agent.post(url) };
        let request = match &self.token {
            Some(token) => request.header("Authorization", format!("Bearer {token}")),
            None => request,
        };
        Self::decode(request.header("Content-Type", "application/json").send(body.to_string().as_bytes()))
    }
    /// A POST that may legitimately run for minutes (real ASR of a reference
    /// clip). It is still a background `Pending` in the UI, so this only lifts
    /// the request's own deadline; it never blocks a frame.
    pub fn send_long(&self, route: &str, body: Value) -> Result<Value, String> {
        let agent = ureq::Agent::config_builder()
            .proxy(None)
            .timeout_global(Some(Duration::from_secs(900)))
            .http_status_as_error(false)
            .build()
            .new_agent();
        let mut request = agent.post(self.url(route)).header("Content-Type", "application/json");
        if let Some(token) = &self.token {
            request = request.header("Authorization", format!("Bearer {token}"));
        }
        Self::decode(request.send(body.to_string().as_bytes()))
    }
    fn decode(response: Result<ureq::http::Response<ureq::Body>, ureq::Error>) -> Result<Value, String> {
        let mut response = response.map_err(|e| e.to_string())?;
        let status = response.status();
        let text = response.body_mut().read_to_string().map_err(|e| e.to_string())?;
        let value: Value = serde_json::from_str(&text).map_err(|_| format!("HTTP {status}: {text}"))?;
        if !status.is_success() {
            let problem = value.get("detail").unwrap_or(&value);
            let reason = problem
                .as_str()
                .or(problem["reason"].as_str())
                .or(problem["message"].as_str())
                .unwrap_or_else(|| status.canonical_reason().unwrap_or("Request failed"));
            let hint = problem["hint"].as_str().or(problem["next_action"].as_str()).unwrap_or("");
            return Err(format!("{reason} {hint}").trim().to_owned());
        }
        Ok(value)
    }
}
pub struct Pending<T>(mpsc::Receiver<Result<T, String>>);
impl<T: Send + 'static> Pending<T> {
    pub fn spawn(context: &eframe::egui::Context, work: impl FnOnce() -> Result<T, String> + Send + 'static) -> Self {
        let (tx, rx) = mpsc::sync_channel(1);
        let context = context.clone();
        thread::spawn(move || {
            let _ = tx.send(work());
            context.request_repaint();
        });
        Self(rx)
    }
    pub fn poll(&self) -> Option<Result<T, String>> {
        match self.0.try_recv() {
            Ok(result) => Some(result),
            Err(mpsc::TryRecvError::Empty) => None,
            Err(mpsc::TryRecvError::Disconnected) => Some(Err("Worker ended without a response.".into())),
        }
    }
}
