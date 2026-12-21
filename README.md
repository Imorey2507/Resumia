# Resumia V2

A self-hosted job preparation workspace that stores your profile and preferences, searches for opportunities, and creates a separate resume PDF for each selected role.

**Preferences → Job search and evaluation → Resume writing and export**

The workflow ends with downloading your resume. You verify job information and submit applications yourself. Resumia does not fill out forms, upload materials, or submit applications to recruiting websites.

[GitHub publishing guide](docs/GITHUB_RELEASE_GUIDE.md) · [Windows deployment](docs/Windows_Deployment.md) · [Privacy and data handling](docs/PRIVACY.md) · [Release notes](docs/RELEASE_NOTES.md) · [Verification record](docs/RELEASE_CHECKS.md)

## Features

- **Editable profiles:** Enter information manually, import text-based PDF or DOCX files, or paste your resume. Review imported information before saving; dates retain their original precision.
- **Flexible preferences:** Describe roles, locations, availability, hard requirements, and preferences in natural language, and set a target number of results.
- **Job discovery:** Each batch uses one network-enabled model request to search and evaluate opportunities. Results include A/B/C ratings, explanations, and source citations. Additional batches run when needed; technical failures have a separate recovery flow.
- **Per-job resumes:** Selected roles enter an ordered queue. Answer 1–3 questions per role, then generate a tailored resume and render its PDF locally before moving to the next role.
- **Independent archives:** Download each PDF as soon as it is ready. Starting new work or editing your profile does not overwrite previous files.
- **Accounts and recovery:** Create the first administrator, add other users, and recover interrupted tasks. Explicitly retrying a model request with an unknown outcome may incur another charge.

Built with **React, TypeScript, Vite, FastAPI, Python, SQLite, and Playwright Chromium**.

## Downloads

| File | Purpose |
| --- | --- |
| `Resumia-2.0.0-github-source.zip` | Source code for development, repository publishing, and custom builds |
| `Resumia-2.0.0-windows-x64.zip` | Windows x64 service installer with the built frontend, uv, and WinSW |
| `*.zip.sha256` | Integrity checksum for the corresponding archive |

The Windows installer requires internet access on first installation to download Python, dependencies, and Chromium. See the deployment guide for installation, service controls, HTTPS, and backups. GitHub's automatically generated source archives do not include Windows installation tools.

## Run locally

Install Python 3.11+, [uv](https://docs.astral.sh/uv/getting-started/installation/), Node.js 20.19+, and npm. From the extracted source directory, run these commands in a macOS or Linux shell:

```sh
uv sync --project backend --frozen --python 3.12
uv run --project backend playwright install chromium
cd frontend
npm ci
npm run build
cd ..
uv run --project backend uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**, create an administrator account, and configure the model in System Settings. On Linux, install any missing browser system dependencies using the [Playwright instructions](https://playwright.dev/python/docs/browsers#install-system-dependencies).

Run a single application process: the web server and background worker share that process. For public deployment, create the administrator locally first, then configure an HTTPS reverse proxy and `APP_ALLOWED_ORIGINS`.

## Model configuration and costs

Supply your own OpenAI API key and a model supporting Responses structured outputs and `web_search`. After saving, explicitly run the model and web-search connection tests. These tests contact the provider and may incur charges.

Optionally, copy `.env.example` to a local `.env` file to set shared defaults. API key and model defaults in the release are empty; account-specific settings can override them. Never upload your real `.env` file.

The normal model request count is **imports + search batches + 2 × selected roles**. Each selected role uses one request for questions and one for writing. PDF rendering, saving, polling, and downloading do not call the model. Web tool actions and explicit retries may incur additional charges.

Keys remain on the server and are not returned by settings read endpoints. **Self-hosting does not mean all processing stays local:** import structuring, job search, questions, and writing send relevant content to the configured model provider. PDF rendering runs locally. See the privacy document for data flows, storage, and backup details.

## Workflow

1. Enter or import your profile, review it, and save it.
2. Set preferences and a target result count, then start searching.
3. Review opportunities, citations, and evaluations. Select roles to add to the internal resume queue.
4. Answer the current role's questions and wait for its PDF; the next role then becomes active.
5. Download and review your resumes before applying independently.

## Development and verification

Backend tests use temporary data and test providers:

```sh
uv run --project backend pytest backend/tests -q
```

For frontend development:

```sh
cd frontend
npm ci
npm run dev
```

Run the uvicorn command above in another terminal. The development frontend is at http://127.0.0.1:5173 and API documentation is at http://127.0.0.1:8000/docs.

On macOS or Linux, run `npm run types` inside `frontend` to regenerate OpenAPI and frontend types, then run `npm run build`. Do not edit `generated.ts` manually.

Run `uv run --project backend python scripts/check_ui.py` for isolated UI acceptance checks with a simulated provider. Generated screenshots stay local and are excluded from release packages. Never use `acceptance_server.py` as the production server.

## Build release packages

From the project root:

```sh
python3 scripts/build_github_release.py
python3 scripts/build_windows_package.py --output release
```

The source packager uses explicit file and directory allowlists. The Windows packager also builds the frontend and bundles pinned tools and third-party notices. Both run path and text privacy checks and generate file manifests and archive checksums. See the publishing guide for uploading source code and release assets.

## Data and limitations

- A fresh installation creates `data/identity.sqlite3` and `data/accounts/<user_id>/`. Release packages contain no existing accounts, default login passwords, or personal profiles.
- Keep runtime data, API keys, imported files, generated PDFs, and migration backups private. Stop the service and back up the complete `data` directory and `.env` before upgrading.
- Scanned-PDF OCR currently requires macOS Vision and Swift. On Windows and Linux, use text-based PDFs, DOCX files, or pasted text.
- Verification covers local backend tests, frontend builds, and extracted-package smoke checks. It does not establish compatibility with every provider or verify Windows service installation on a real server.
- Job information can become outdated, and generated content requires human review.

## License

Resumia is licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0-only)**. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Third-party dependencies and bundled tools retain their own licenses; the Windows package includes their notices.

The application footer links to the source code and license for this release. When deploying a modified version, retain license notices and update the source link to the complete corresponding source for the running version. Refer to LICENSE for the full terms.
