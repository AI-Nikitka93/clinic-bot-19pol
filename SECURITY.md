# Security Policy

## Supported Versions
Only the `main` branch is actively supported with security updates. 

| Version | Supported          |
| ------- | ------------------ |
| `main`  | :white_check_mark: |
| older   | :x:                |

## Reporting a Vulnerability

If you discover a security vulnerability within this project, please DO NOT create a public issue. 
Instead, reach out directly to the maintainer via Telegram or email (if provided in their GitHub profile).

## Supply Chain & Deployment Security
Since this project relies on **GitHub Actions** and **Vercel Serverless**, we adhere to the following supply chain protections:

1. **Least-Privilege Tokens**: GitHub Actions workflows should use least-privilege `GITHUB_TOKEN` permissions.
2. **Action Pinning**: For sensitive workflows, third-party GitHub Actions should be pinned to their exact SHA hash instead of a mutable tag (e.g., `uses: actions/checkout@v4` vs exact SHA).
3. **Secret Isolation**: Secrets (`BOT_TOKEN`, `DATABASE_URL`) are stored in Vercel environment variables and GitHub Repository Secrets. They are never logged to console outputs.
4. **Fork Pull Requests**: We do not use dangerous `pull_request_target` triggers that execute untrusted code with privileged secrets. If privileged CI is needed for forks, a safe `workflow_run` split is required.
