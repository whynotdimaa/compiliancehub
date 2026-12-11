import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "../api";
import { useAuth } from "../App";
import { Spinner } from "../components/ui";
import type { UserOut, UserRole } from "../types";

const ROLES: { value: UserRole; can: string }[] = [
  { value: "viewer", can: "search and ask" },
  { value: "auditor", can: "also upload and run evaluations" },
  { value: "admin", can: "also delete documents and manage the team" },
];

const message = (err: unknown, fallback: string) => (err instanceof ApiError ? err.message : fallback);

export function Team() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  return (
    <>
      <div className="page-head">
        <div>
          <h1>{isAdmin ? "Team" : "Account"}</h1>
          <p className="desc">
            {isAdmin
              ? `Roles add up: ${ROLES.map((r) => `${r.value}s can ${r.can}`).join("; ")}.`
              : `You are signed in as ${user?.email} with the ${user?.role} role.`}
          </p>
        </div>
      </div>
      {isAdmin && <Members selfId={user.id} />}
      <ChangePassword />
    </>
  );
}

function Members({ selfId }: { selfId: string }) {
  const [users, setUsers] = useState<UserOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<UserRole>("viewer");

  const refresh = useCallback(async () => {
    try {
      setUsers(await api.listUsers());
    } catch (err) {
      setError(message(err, "Failed to load the team"));
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function run(action: () => Promise<unknown>, fallback: string): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      await action();
      await refresh();
      return true;
    } catch (err) {
      setError(message(err, fallback));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function add(event: React.FormEvent) {
    event.preventDefault();
    const added = await run(
      () => api.createUser({ email, full_name: fullName, password, role }),
      "Failed to add the user",
    );
    if (added) {
      setEmail("");
      setFullName("");
      setPassword("");
    }
  }

  function remove(member: UserOut) {
    if (window.confirm(`Remove ${member.email} from the workspace?`)) {
      run(() => api.deleteUser(member.id), "Failed to remove the user");
    }
  }

  return (
    <>
      <form className="card form-row" onSubmit={add}>
        <div className="field">
          <label htmlFor="m-email">Email</label>
          <input id="m-email" className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="m-name">Name</label>
          <input id="m-name" className="input" value={fullName} onChange={(e) => setFullName(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="m-password">Initial password</label>
          <input id="m-password" className="input" type="password" required minLength={8} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="m-role">Role</label>
          <RoleSelect id="m-role" value={role} onChange={setRole} />
        </div>
        <button className="btn btn-primary" disabled={busy}>{busy ? <Spinner /> : "Add member"}</button>
      </form>

      {error && <div className="error-note" style={{ marginTop: 16 }}>{error}</div>}

      {users && (
        <div className="table-wrap">
          <table className="data">
            <thead>
              <tr><th>Member</th><th>Role</th><th /></tr>
            </thead>
            <tbody>
              {users.map((member) => (
                <tr key={member.id}>
                  <td>
                    <div className="doc-title">{member.full_name || member.email}</div>
                    {member.full_name && <div className="doc-file">{member.email}</div>}
                  </td>
                  {member.id === selfId ? (
                    <td colSpan={2} style={{ textTransform: "capitalize" }}>{member.role} (you)</td>
                  ) : (
                    <>
                      <td>
                        <RoleSelect
                          label={`Role of ${member.email}`}
                          value={member.role}
                          disabled={busy}
                          onChange={(next) => run(() => api.updateUserRole(member.id, next), "Failed to change the role")}
                        />
                      </td>
                      <td>
                        <button className="btn btn-danger-ghost" disabled={busy} onClick={() => remove(member)}>Remove</button>
                      </td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function RoleSelect({ id, label, value, disabled, onChange }: {
  id?: string;
  label?: string;
  value: UserRole;
  disabled?: boolean;
  onChange: (role: UserRole) => void;
}) {
  return (
    <select id={id} aria-label={label} className="select" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value as UserRole)}>
      {ROLES.map((r) => <option key={r.value} value={r.value}>{r.value}</option>)}
    </select>
  );
}

function ChangePassword() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setDone(false);
    setError(null);
    try {
      await api.changePassword(current, next);
      setCurrent("");
      setNext("");
      setDone(true);
    } catch (err) {
      setError(message(err, "Failed to change the password"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="section">
      <h2>Your password</h2>
      <form className="card form-row" onSubmit={submit}>
        <div className="field">
          <label htmlFor="p-current">Current password</label>
          <input id="p-current" className="input" type="password" required autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="p-new">New password</label>
          <input id="p-new" className="input" type="password" required minLength={8} autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
        </div>
        <button className="btn btn-ghost" disabled={busy}>{busy ? <Spinner /> : "Change password"}</button>
      </form>
      {error && <div className="error-note" style={{ marginTop: 12 }}>{error}</div>}
      {done && <div className="ok-note">Password changed.</div>}
    </section>
  );
}
