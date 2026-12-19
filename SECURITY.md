# Security

## Supported versions

The latest release on `main` gets fixes. Older tags do not.

## What sitegrab trusts

- **Remote content.** Saved HTML, CSS and JS run in the browser when you open a grab, exactly
  as they would on the origin site. A grab is not sandboxed: scripts in the saved page can
  reach the internet and can read files the browser exposes to `file://` pages.
- **Cookies.** `--cookie` values are passed to the target site. They are not written to the
  output folder, but they do appear in nothing else — check before sharing a grab made from a
  logged-in session.
- **Paths.** Server-controlled URL paths are sanitised per component, reserved Windows names
  are escaped, and zip extraction checks for traversal. No path in a grab should escape the
  output folder.

## Reporting

Open a private advisory at `https://github.com/thebigman1244/sitegrab/security/advisories/new`,
or email the maintainer listed on the profile. Include the version and a minimal reproducer.
Please do not open a public issue until a fix is out.
