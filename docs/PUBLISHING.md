# Publishing this repo to GitHub

`scripts/publish.sh` creates the repository, pushes it, and sets the housekeeping
GitHub expects (description, topics, issue labels).

## One-time setup

```sh
gh auth login
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

## Publish

```sh
# from the repository root
./scripts/publish.sh sitegrab

# or pick a different name / visibility
./scripts/publish.sh my-mirror-tool private
```

The script is safe to re-run: it commits anything pending, creates the remote only
if it is missing, and pushes to `main`.

Windows: `powershell -ExecutionPolicy Bypass -File scripts/publish.ps1 sitegrab`

## What the script does not do

- It does not publish to PyPI. That runs from the `v*` tag workflow once
  `PYPI_API_TOKEN` is set as a repository secret.
- It does not create a license for you; `LICENSE` is already MIT.
