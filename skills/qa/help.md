# /claudna:qa

Tests a running app in a headless browser.

## Usage

```
/claudna:qa [<mode>] [options] [focus-area]
```

## Modes

| Mode | What it does |
|---|---|
| `test` | Finds bugs, fixes and commits them, then re-checks. |
| `report` | Finds bugs and reports them. No code changes. |
| `canary` | Watches pages after a deploy against a baseline. |
| `benchmark` | Compares performance with a baseline. |
| `browse` | Drives the browser: navigate, click, screenshot, verify. |
| `cookies` | Imports cookies from your browser for signed-in testing. |
| `crawl` | Finds routes, screenshots every page and checks each one. |

With no mode it is inferred from your wording. Headless runs must name it.

## Options

| Option | Default | Values | What it does |
|---|---|---|---|
| `--auto` | off | flag | `crawl` only: no questions. Needs `--url` or `--local`. |
| `--deep` | off | flag | `crawl`: clicks controls, submits forms and tries chats. |
| `--output` | `artifacts` | `artifacts`, `docs`, `github`, `vault`, `notion`, `session` | Where results go. `github` files issues. `crawl` cannot use `session`. |
| `--url` | not set | base URL | `crawl`: the deployed site to visit. |
| `--local` | off | flag | `crawl`: starts the project's dev server and visits it. |

`crawl` asks for a site when you give neither `--url` nor `--local`.

## Examples

```
/claudna:qa report
/claudna:qa crawl --url https://app.example.com --deep
/claudna:qa crawl --local --auto only the dashboard pages
```
