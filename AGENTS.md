# Repository Guidelines

## Project Structure & Module Organization
This repository is a script-oriented Python workspace for ETF/stock strategy research, QMT live-trading scripts, and generated data artifacts.

- Root `*.py` files contain the main strategies and utilities, for example `dual_thrust_optimize_159949.py`, `build_xgb60m_training_csv.py`, and `qmt_init_env_check.py`.
- Root `*.csv` and `*.json` files are input data, parameter-search outputs, or model/feature artifacts. Update them only when the related script output is intentionally part of the change.
- `oss_*_site/` contains the static site (`index.html`, `404.html`) and OSS upload helper.
- `Quantstrategy/` is a local Python virtual environment. Do not edit vendored packages or generated cache files there.
- `__pycache__/` and `.codex/` are generated/local agent state and should not be treated as source.
- `version/` holds manual strategy snapshots (lightweight version control when Git is not in use). Layout: `version/<策略名>/YYYYMMDD_vN_<策略名>_<说明>.py`. The log file `策略版本记录.md` (repo root) lists each archived file, its source, and a short note.

**Before materially editing a main strategy** (e.g. `ETF动量轮动5m.py`, `ETF动量轮动5m_0940交易价.py`, `ETF动量轮动5m_V6.py`, `dual thrust策略.py`): copy the current file into the matching `version/<策略名>/` path with the naming above, bump `vN` as needed, then add one row to the table in `策略版本记录.md` unless the user opts out of archiving for a trivial change.

## Build, Test, and Development Commands
There is no package build system. Run scripts directly with the project interpreter when available:

```powershell
.\Quantstrategy\Scripts\python.exe qmt_init_env_check.py
.\Quantstrategy\Scripts\python.exe dual_thrust_optimize_159949.py --quick
.\Quantstrategy\Scripts\python.exe build_xgb60m_training_csv.py
```

## Aliyun OSS

### Static website upload (`oss_*_site/`)
Set the required `ALIYUN_OSS_*` environment variables, then run:

```powershell
cd oss_ETF*
..\Quantstrategy\Scripts\python.exe upload_to_oss.py
```

This path uses the official **`oss2`** SDK (see script header for exact variable names).

### Live strategy state: HTTP API + V1 signature (no `oss2`)
Some QMT runtimes lack `oss2` or restrict local file I.O. Those strategies persist state with **`requests`** and the **OSS classic V1** Authorization scheme (see `version/**/*_OSS_HTTP.py`, `策略版本记录.md`, and root strategies that mention OSS HTTP in their header).

**Bucket：** 所有策略 `OSS_BUCKET_NAME` 一律用 **`quantlily`**（含新建、另存、OSS 账本改造）。不要写 `quantstategy-fwh` 或其他 bucket。环境变量默认值也必须是 `quantlily`。策略之间用不同 `OSS_OBJECT_PREFIX` 隔离账本，不要换 bucket。

| Topic | Convention |
|--------|--------------|
| Endpoint | Virtual-hosted style: `https://quantlily.oss-cn-shanghai.aliyuncs.com` |
| Object URL | `endpoint + '/' + urllib.parse.quote(object_key, safe='/')` so `/` in keys stays a path separator |
| String to sign | Five lines joined with `\n`: HTTP verb, `Content-MD5` (often empty), `Content-Type`, `Date` (GMT, e.g. `%a, %d %b %Y %H:%M:%S GMT` in UTC), canonical resource `/<bucket>/<object_key>` |
| Signature | `base64( HMAC-SHA1(access_key_secret, string_to_sign) )` |
| Request headers | Same `Date` as in the string to sign; `Authorization: OSS <AccessKeyId>:<signature>`; include `Content-Type` on `PUT` when signing with a non-empty content type |
| Read | `GET`; many strategies treat **404** as missing object (e.g. empty body) for first-run init |
| Write | `PUT` with UTF-8 body; success typically **200** or **204** |
| Key layout | Per-strategy prefix constant (e.g. `…/position.json`, `…/tradelog.txt`); ledger-style variants are noted in `策略版本记录.md` |
| Credentials | Use environment variables (e.g. `OSS_ACCESS_KEY_ID` / `OSS_ACCESS_KEY_SECRET` or `ALIYUN_*` aliases consistent with each script); **never commit keys**. Rotate any key that may have been exposed. |

## Coding Style & Naming Conventions
Use 4-space indentation and keep constants in uppercase, matching existing strategy files (`INITIAL_CASH`, `FEE_RATE`, `CODE_LIST`). Prefer descriptive function names such as `load_ohlcv_csv` and `precompute_range_arrays`. Preserve existing file encodings and headers (`# -*- coding: utf-8 -*-` or `#encoding:gbk`) when editing localized scripts. Keep strategy parameters near the top of each file and avoid hardcoding new local absolute paths.

## Testing Guidelines
No formal test suite is configured. Validate changes by running the narrowest relevant script with a quick or small-data mode when available, then inspect generated CSV/JSON outputs for expected columns, row counts, and parameter values. For QMT/live-trading edits, run environment checks first and avoid live order paths unless explicitly intended.

## Commit & Pull Request Guidelines
Git history is not available in this workspace, so use concise imperative commit subjects such as `Update dual thrust parameter search`. Pull requests should state the strategy affected, data files changed, exact commands run, and any generated artifacts. Include screenshots for `oss_*_site/` UI changes.

## Security & Configuration Tips
Keep broker credentials, OSS keys, and machine-specific paths out of source. Use environment variables for upload credentials and document any required local path changes in the PR description. For OSS, distinguish the **`oss2`** upload flow from the **HTTP + V1 signature** live-strategy flow (see **Aliyun OSS** above).
