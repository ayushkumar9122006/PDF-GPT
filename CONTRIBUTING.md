# Contributing

Thank you for helping to improve PDF-GPT.

**Reporting a bug.** Open an issue with the steps to reproduce it, your operating system, Python version and Ollama model, and the relevant lines of `logs/app.log`. Do not attach confidential PDFs. Report security problems as described in [SECURITY.md](SECURITY.md).

**Changing code**

1. For larger changes, open an issue first to agree on the approach.
2. Set up the project as described in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).
3. Create a branch from `main`, named `feature/...`, `fix/...` or `docs/...`.
4. Make one focused change. Bug fixes come with a test that fails without them.
5. Run `ruff check .`, `ruff format .` and `pytest`. Run `pytest -m integration` too if you changed chunking, retrieval or the prompt.
6. Update the documentation if behaviour, settings or endpoints change, and add a line to [CHANGELOG.md](CHANGELOG.md).
7. Open a pull request that says what changed, why, and how you tested it.

**Style.** Ruff defines the formatting. Use type hints in function signatures and comments for reasons rather than descriptions. New dependencies need a justification: the project should stay easy to install.
