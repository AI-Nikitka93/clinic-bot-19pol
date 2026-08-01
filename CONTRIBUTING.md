# Contributing to Clinic Ticket Monitor

First off, thanks for taking the time to contribute! This project was originally built for personal use, but community improvements are always welcome.

## How to Contribute
1. Fork the repo and create your branch from `main`.
2. If you've added code that should be tested, add tests.
3. If you've changed APIs or features, update the documentation.
4. Ensure your code lints and passes tests (we use standard Python tooling).
5. Open a Pull Request!

## Local Development Setup
1. Clone the repository: `git clone https://github.com/AI-Nikitka93/clinic-bot-19pol.git`
2. Set up a virtual environment: `python -m venv .venv`
3. Activate the virtual environment:
   - Windows: `.venv\Scripts\activate`
   - Mac/Linux: `source .venv/bin/activate`
4. Install dependencies: `pip install -r requirements.txt` (or use `uv sync`)
5. Copy `.env.example` to `.env` and fill in your details (database, redis, bot token).

## Testing
This project uses `pytest` for testing. You can find the test suite in the `tests/` directory.
1. Make sure you have installed development dependencies (like `pytest` and `pytest-asyncio` if applicable).
2. Run tests: `pytest tests/`

## Submitting Issues
- **Bugs:** Use the Bug Report issue template. Provide clear steps to reproduce and system logs.
- **Features:** Use the Feature Request template. Explain *why* the feature is needed.

## Pull Request Process
1. Follow the PR template.
2. Link any related issues.
3. Request review from maintainers.
