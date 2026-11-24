CREATE TABLE IF NOT EXISTS schema_versions(version INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS tenants(id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(
 id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
 username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('owner','employee')), active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS imports(
 id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
 uploader_id TEXT NOT NULL REFERENCES users(id), filename TEXT NOT NULL,
 sha256 TEXT NOT NULL, preview TEXT NOT NULL, created_at TEXT NOT NULL,
 UNIQUE(tenant_id,uploader_id,sha256)
);
CREATE TABLE IF NOT EXISTS audit_logs(
 id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, user_id TEXT NOT NULL,
 action TEXT NOT NULL, resource_id TEXT NOT NULL, created_at TEXT NOT NULL
);
INSERT OR IGNORE INTO schema_versions VALUES(1);
