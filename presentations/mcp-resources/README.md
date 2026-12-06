# MCP Resources for ScoutBot

A short Marp deck (15 slides): what MCP resources are, and one resource ScoutBot
could read in its workflow, a customer's recent orders.

`mcp-resources.md` is self-contained: the theme is inline, there are no images and
no links to other files. Copy it anywhere.

## View or export

- **VS Code:** install the "Marp for VS Code" extension, open the file, open the
  preview.
- **Command line** (Node.js):

  ```sh
  npx @marp-team/marp-cli mcp-resources.md -o mcp-resources.html  # one HTML file
  npx @marp-team/marp-cli mcp-resources.md --pdf                   # PDF
  ```

Plain markdown only, no HTML: it renders the same everywhere.

The example code was checked with the MCP Python SDK 1.30 over an in-memory session.
