import { useEffect, useState } from "react";
import { lang, lbl, setLang } from "./i18n";

/** Who is using the server: accounts exist only on a multi-user server (see backend session.py). */
export interface Me { enabled: boolean; user: string | null; admin: boolean; must_change: boolean; min_password?: number }

const send = async <T,>(path: string, body?: unknown): Promise<T> => {
  const r = await fetch(path, body === undefined ? undefined : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({ detail: r.statusText }))).detail ?? r.statusText);
  return r.json() as Promise<T>;
};
/** The app on this computer has no accounts; a server without the endpoint is treated the same. */
export const whoAmI = (): Promise<Me> => send<Me>("/api/auth/me").catch(() => ({ enabled: false, user: null, admin: false, must_change: false }));
export const logout = async () => { await send("/api/auth/logout", {}).catch(() => undefined); window.location.reload(); };

/** The first screen of a multi-user server: log in, or make a new account. */
export function Login({ minPassword }: { minPassword: number }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (mode === "register" && password !== again) { setError(lbl("2 回入力したパスワードが一致しません")); return; }
    setBusy(true); setError(null);
    try {
      await send<Me>(mode === "login" ? "/api/auth/login" : "/api/auth/register", { name, password });
      window.location.reload();
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); setBusy(false); }
  };
  return (
    <div className="login-page">
      <form className="login-box" onSubmit={(e) => void submit(e)}>
        <div className="login-brand"><img src="./logo.png" alt="" width={36} height={36} /><strong>Irisflow</strong></div>
        <div className="login-tabs" role="tablist">
          <button type="button" role="tab" aria-selected={mode === "login"} className={mode === "login" ? "active" : ""} onClick={() => { setMode("login"); setError(null); }}>{lbl("ログイン")}</button>
          <button type="button" role="tab" aria-selected={mode === "register"} className={mode === "register" ? "active" : ""} onClick={() => { setMode("register"); setError(null); }}>{lbl("新しく登録")}</button>
        </div>
        {error && <div className="modal-error" role="alert">{error}</div>}
        <label><span>{lbl("名前")}</span>
          <input aria-label={lbl("名前")} value={name} onChange={(e) => setName(e.target.value)} autoComplete="username" autoFocus required maxLength={32} /></label>
        <label><span>{lbl("パスワード")}</span>
          <input aria-label={lbl("パスワード")} type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === "login" ? "current-password" : "new-password"} required minLength={mode === "register" ? minPassword : undefined} /></label>
        {mode === "register" && (
          <>
            <label><span>{lbl("パスワード(もう一度)")}</span>
              <input aria-label={lbl("パスワード(もう一度)")} type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" required /></label>
            <p className="note">
              {lang === "ja"
                ? `名前は 1〜32 文字(文字・数字・「_」「.」「-」)、パスワードは ${minPassword} 文字以上です。データと解析は名前ごとに分かれ、ほかの人からは見えません。パスワードを忘れたときは、管理者に仮のパスワードを出してもらいます。`
                : `The name has 1 to 32 characters (letters, digits, "_", ".", "-"); the password at least ${minPassword}. Data and analysis are kept per name and nobody else sees them. If you forget the password, an administrator issues a temporary one.`}
            </p>
          </>
        )}
        <button type="submit" className="primary" disabled={busy}>{busy ? lbl("確認中…") : mode === "login" ? lbl("ログイン") : lbl("登録して始める")}</button>
        <button type="button" className="plain login-lang" onClick={() => setLang(lang === "ja" ? "en" : "ja")}>{lang === "ja" ? "English" : "日本語"}</button>
      </form>
    </div>
  );
}

/** Change the own password; for an administrator also: temporary passwords for users who forgot theirs. */
export function AccountDialog({ me, onClose }: { me: Me; onClose(): void }) {
  const [old, setOld] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [users, setUsers] = useState<{ name: string; admin: boolean; must_change: boolean }[] | null>(null);
  const [temp, setTemp] = useState<{ name: string; password: string } | null>(null);
  const forced = me.must_change && !done; // after a reset the temporary password has to be replaced before anything else
  useEffect(() => { if (me.admin) send<{ users: typeof users }>("/api/auth/users").then((r) => setUsers(r.users)).catch(() => undefined); }, [me.admin]);
  const change = async (e: React.FormEvent) => {
    e.preventDefault();
    if (next !== again) { setError(lbl("2 回入力したパスワードが一致しません")); return; }
    setError(null);
    try {
      await send("/api/auth/password", { old, new: next });
      setOld(""); setNext(""); setAgain(""); setDone(lbl("パスワードを変更しました"));
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
  };
  const reset = async (name: string) => {
    if (!window.confirm(lang === "ja" ? `${name} さんのパスワードを仮のものに置き換えます。今のパスワードは使えなくなり、ログイン中の画面も閉じます。よろしいですか?` : `Replace the password of ${name} with a temporary one? The current password stops working and that user is logged out.`)) return;
    setError(null);
    try { setTemp(await send<{ name: string; password: string }>("/api/auth/reset", { name })); } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
  };
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget && !forced) onClose(); }}>
      <div className="modal" role="dialog" aria-label={lbl("アカウント")}>
        <div className="modal-head">{lbl("アカウント")}: {me.user}{me.admin ? `(${lbl("管理者")})` : ""}</div>
        <div className="unmix-body">
          {forced && <div className="wiz-note" role="note">{lang === "ja" ? "仮のパスワードでログインしています。新しいパスワードを決めてください(「今のパスワード」には仮のパスワードを入れます)。" : "You logged in with a temporary password. Choose a new one (enter the temporary password as the current password)."}</div>}
          {error && <div className="modal-error" role="alert">{error}</div>}
          {done && <div className="note" role="status">{done}</div>}
          <form className="account-form" onSubmit={(e) => void change(e)}>
            <div className="label">{lbl("パスワードを変更")}</div>
            <label><span>{lbl("今のパスワード")}</span><input aria-label={lbl("今のパスワード")} type="password" value={old} onChange={(e) => setOld(e.target.value)} autoComplete="current-password" required /></label>
            <label><span>{lbl("新しいパスワード")}</span><input aria-label={lbl("新しいパスワード")} type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" required minLength={me.min_password ?? 8} /></label>
            <label><span>{lbl("新しいパスワード(もう一度)")}</span><input aria-label={lbl("新しいパスワード(もう一度)")} type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" required /></label>
            <div><button type="submit" className="primary">{lbl("変更")}</button></div>
          </form>
          {me.admin && users && (
            <>
              <div className="label">{lbl("利用者")}({users.length})</div>
              <p className="note">{lang === "ja" ? "パスワードを忘れた人には、ここで仮のパスワードを出して伝えてください。その人は次のログインで新しいパスワードを決めます。データは消えません。" : "For a user who forgot the password, issue a temporary one here and pass it on. The user chooses a new password at the next login. No data is lost."}</p>
              {temp && <div className="wiz-note" role="status">{lang === "ja" ? `${temp.name} さんの仮のパスワード: ` : `Temporary password for ${temp.name}: `}<code className="temp-password">{temp.password}</code>{lang === "ja" ? "(この画面を閉じると、もう表示できません)" : " (it cannot be shown again after this window is closed)"}</div>}
              <div className="table-wrap">
                <table className="grid-table">
                  <thead><tr><th>{lbl("名前")}</th><th>{lbl("状態")}</th><th /></tr></thead>
                  <tbody>
                    {users.map((u) => (
                      <tr key={u.name}>
                        <td>{u.name}</td>
                        <td className="muted">{[u.admin ? lbl("管理者") : "", u.must_change ? lbl("仮のパスワード") : ""].filter(Boolean).join(lang === "ja" ? "・" : ", ")}</td>
                        <td>{u.name !== me.user && <button type="button" className="plain" onClick={() => void reset(u.name)}>{lbl("仮のパスワードを出す")}</button>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
        <div className="modal-foot">
          <button type="button" onClick={() => void logout()}>{lbl("ログアウト")}</button>
          {!forced && <button type="button" onClick={onClose}>{lbl("閉じる")}</button>}
        </div>
      </div>
    </div>
  );
}
