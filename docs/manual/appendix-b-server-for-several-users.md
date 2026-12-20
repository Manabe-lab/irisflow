# Appendix B. A server for several users

IrisFlow can run on one computer of the laboratory and be used from the browsers of the others. Each user then
has a separate workspace and folder. This appendix is for the person who sets the server up. It needs an
IrisFlow installed from the source (see "Install and run" in the [README](../../README.md)).

## B.1 Starting the server

```
cd backend
CYTOWB_MULTIUSER=1 CYTOWB_USER_ROOT=/data/irisflow_users CYTOWB_SHARED_DIRS=/data/facs:/data/archive \
    ../.venv/bin/python -m cytowb.app --serve --host 0.0.0.0 --port 8765
```

| Setting | |
|---|---|
| `--serve` | Server mode: no window is opened on the server itself. |
| `--host`, `--port` | The address and port to listen on. `127.0.0.1` (the default) is reachable from the server only; `0.0.0.0` from the network. |
| `CYTOWB_MULTIUSER=1` | Separate users. Without it, everybody who opens the address works in the same workspace. |
| `CYTOWB_USER_ROOT` | The folder that holds one folder per user (default `~/irisflow_data`). |
| `CYTOWB_SHARED_DIRS` | Folders every user may read, separated by `:` — for example where the instruments write their files. IrisFlow never writes to them. |
| `CYTOWB_ADMINS` | Names of users who may issue temporary passwords, separated by commas, in addition to the first user registered. |
| `CYTOWB_RESERVED_NAMES` | Names that cannot be registered, separated by commas. |
| `CYTOWB_UPLOAD_MAX_GB` | The largest upload accepted, in GB (default 8). |
| `CYTOWB_DOWNLOADS` | A folder with the standalone packages; when set, the File menu offers them for download. |
| `CYTOWB_RSCRIPT`, `CYTOWB_R_LIBS` | R for the features of [chapter 11](11-features-that-use-r.md). |

Users then open `http://<name of the server>:8765` in their browser.

## B.2 What a user sees

- **Accounts.** The first screen offers **Log in** and **Register**. A user chooses a name and a password of at
  least 8 characters. Anyone who can reach the address can register, so limit who can reach it (B.4).
- **Folders.** The file window shows the user's own folder and the shared folders. Files dropped on the window
  are uploaded into the own folder (`uploads`); files made by analyses go to `derived`; workspaces can be saved
  in the own folder only. Nobody sees another user's files or analysis.
- **Continuing.** The work is kept on the server. After logging out, or from another computer, logging in
  again continues where the work was left. A login is remembered by the browser for 30 days.
- **Taking results home.** **File ▸ Download workspace…** and **Save everything (ZIP)** bring the analysis to
  the user's own computer.

## B.3 Passwords

- **File ▸ Account…** changes the own password.
- The **first user registered is an administrator**; more can be named with `CYTOWB_ADMINS`. An administrator
  sees the list of users under **Account…** and can issue a **temporary password** for a user who forgot
  theirs. It is shown once; the user has to choose a new one at the next login.
- From the shell of the server, `python -m cytowb.app --reset-password NAME` does the same, and
  `--list-users` prints the registered users. Run them with the same `CYTOWB_USER_ROOT`.
- Passwords are not stored, only a salted hash (scrypt). The account files are in `.accounts` below the user
  root, which cannot be read through IrisFlow.

## B.4 Safety

- **Use HTTPS when the server can be reached from outside your own network.** IrisFlow itself speaks plain
  HTTP: put it behind a reverse proxy (nginx, Caddy, or a tunnel service) that provides HTTPS and passes the
  header `X-Forwarded-Proto`. Without HTTPS, passwords cross the network unencrypted.
- **Registration is open** to whoever reaches the address. Keep the server inside the laboratory network or
  behind a VPN, or restrict access in the reverse proxy.
- **Back up the user root.** It holds the uploads, the derived files and the automatic saves of every user.
- **The measured data** in the shared folders are only read.

## B.5 Load

All users share the memory and the processors of the server. Opening files and gating are light. A UMAP or a
clustering on several hundred thousand events occupies processors for minutes and memory in proportion to the
data; several of them at the same time slow each other down. Calculations of one user run one after the other.
