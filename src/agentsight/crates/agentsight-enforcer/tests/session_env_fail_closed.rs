//! Verifies that builds of `agentsight-enforcer` without `cgroup-session-guard`
//! fail closed instead of silently binding a socket and serving fallback backends.

use std::process::Command;

#[cfg(unix)]
fn spawn_enforcer_with_env(key: &str, value: &std::ffi::OsStr) -> (std::process::Output, bool) {
    use std::os::unix::fs::PermissionsExt;

    let dir = std::env::temp_dir().join(format!(
        "agentsight-enforcer-session-guard-{}-{key}",
        std::process::id()
    ));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).expect("create temp dir");
    std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700)).expect("chmod temp dir");
    let sock = dir.join("enforcer.sock");

    let output = Command::new(env!("CARGO_BIN_EXE_agentsight-enforcer"))
        .env("AGENTSIGHT_ENFORCER_SOCKET", &sock)
        .env(key, value)
        .output()
        .expect("run agentsight-enforcer");
    let socket_created = sock.exists();
    let _ = std::fs::remove_dir_all(&dir);
    (output, socket_created)
}

#[cfg(unix)]
#[test]
fn session_config_env_fails_closed_without_binding_socket() {
    use std::os::unix::fs::PermissionsExt;

    let cfg_dir = std::env::temp_dir().join(format!(
        "agentsight-enforcer-session-cfg-{}",
        std::process::id()
    ));
    let _ = std::fs::remove_dir_all(&cfg_dir);
    std::fs::create_dir_all(&cfg_dir).expect("create cfg dir");
    let cfg_path = cfg_dir.join("session.json");
    std::fs::write(&cfg_path, "{}").expect("write config");
    std::fs::set_permissions(&cfg_path, std::fs::Permissions::from_mode(0o600))
        .expect("chmod config");

    let (output, socket_created) =
        spawn_enforcer_with_env("AGENTSIGHT_SESSION_CONFIG", cfg_path.as_os_str());
    let _ = std::fs::remove_dir_all(&cfg_dir);

    assert!(!output.status.success(), "enforcer must exit non-zero");
    assert!(!socket_created, "enforcer must not create or bind socket");
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        stderr.contains("AGENTSIGHT_SESSION_CONFIG="),
        "stderr missing var name: {stderr}"
    );
    assert!(
        stderr.contains("cgroup-session-guard"),
        "stderr missing feature name: {stderr}"
    );
    assert!(
        stderr.contains("no fallback execution is permitted"),
        "stderr missing fail-closed diagnostic: {stderr}"
    );
}

#[cfg(unix)]
#[test]
fn session_bootstrap_fd_env_fails_closed_without_binding_socket() {
    let (output, socket_created) =
        spawn_enforcer_with_env("AGENTSIGHT_SESSION_BOOTSTRAP_FD", std::ffi::OsStr::new("4"));

    assert!(!output.status.success(), "enforcer must exit non-zero");
    assert!(!socket_created, "enforcer must not create or bind socket");
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        stderr.contains("AGENTSIGHT_SESSION_BOOTSTRAP_FD="),
        "stderr missing var name: {stderr}"
    );
    assert!(
        stderr.contains("cgroup-session-guard"),
        "stderr missing feature name: {stderr}"
    );
    assert!(
        stderr.contains("no fallback execution is permitted"),
        "stderr missing fail-closed diagnostic: {stderr}"
    );
}

#[cfg(all(unix, not(feature = "cgroup-file-guard")))]
#[test]
fn cgroup_config_env_still_fails_closed_without_cgroup_file_guard() {
    let (output, socket_created) = spawn_enforcer_with_env(
        "AGENTSIGHT_CGROUP_CONFIG",
        std::ffi::OsStr::new("/tmp/cgroup.json"),
    );

    assert!(!output.status.success(), "enforcer must exit non-zero");
    assert!(!socket_created, "enforcer must not create or bind socket");
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        stderr.contains("cgroup-file-guard holder entry"),
        "stderr missing cgroup-file-guard diagnostic: {stderr}"
    );
}
