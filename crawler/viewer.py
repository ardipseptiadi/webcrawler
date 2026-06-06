from __future__ import annotations

import argparse
import html
import json
import sqlite3
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit


DEFAULT_QUERY = """select url, title, canonical_url, language, needs_render, created_at
from pages
order by created_at desc
limit 50"""

ALLOWED_QUERY_PREFIXES = ("select", "with", "pragma table_info", "pragma index_list", "pragma foreign_key_list")


@dataclass(frozen=True)
class ViewerConfig:
    db_path: Path
    object_root: Path
    host: str = "127.0.0.1"
    port: int = 8765


class CrawlDataReader:
    def __init__(self, db_path: Path, object_root: Path) -> None:
        self.db_path = db_path
        self.object_root = object_root

    def connect(self) -> sqlite3.Connection:
        uri = f"file:{self.db_path.resolve()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True)
        connection.row_factory = sqlite3.Row
        return connection

    def summary(self) -> dict[str, Any]:
        with self.connect() as connection:
            return {
                "urls": _scalar(connection, "select count(*) from urls"),
                "pages": _scalar(connection, "select count(*) from pages"),
                "attempts": _scalar(connection, "select count(*) from crawl_attempts"),
                "failures": _scalar(connection, "select count(*) from failures"),
                "duplicates": _scalar(connection, "select count(*) from urls where state = 'duplicate'"),
                "render_needed": _scalar(connection, "select count(*) from pages where needs_render = 1"),
                "states": _rows(connection, "select state, count(*) as count from urls group by state order by count desc"),
                "failures_by_class": _rows(connection, "select failure_class, count(*) as count from failures group by failure_class order by count desc"),
            }

    def pages(self, limit: int = 50) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return _rows(
                connection,
                """
                select url, title, language, needs_render, text_object_key, created_at
                from pages
                order by created_at desc
                limit ?
                """,
                (limit,),
            )

    def page(self, url: str) -> sqlite3.Row | None:
        with self.connect() as connection:
            row = connection.execute("select * from pages where url = ?", (url,)).fetchone()
            return row

    def recent_failures(self, limit: int = 25) -> list[sqlite3.Row]:
        with self.connect() as connection:
            return _rows(
                connection,
                """
                select url, failure_class, message, retryable, status, created_at
                from failures
                order by created_at desc
                limit ?
                """,
                (limit,),
            )

    def run_query(self, sql: str, limit: int = 200) -> tuple[list[str], list[sqlite3.Row]]:
        cleaned = sql.strip()
        if not _is_read_only_query(cleaned):
            raise ValueError("Only read-only SELECT, WITH, and safe PRAGMA queries are allowed.")
        with self.connect() as connection:
            cursor = connection.execute(cleaned)
            rows = cursor.fetchmany(limit)
            columns = [item[0] for item in cursor.description or []]
            return columns, rows

    def read_object_text(self, object_key: str | None, max_chars: int = 20_000) -> str:
        if not object_key:
            return ""
        path = Path(object_key)
        if not path.is_absolute():
            path = self.object_root / object_key
        resolved = path.resolve()
        allowed_root = self.object_root.resolve()
        if allowed_root not in resolved.parents and resolved != allowed_root:
            return "Object path is outside the configured object root."
        if not resolved.exists():
            return f"Object not found: {resolved}"
        return resolved.read_text(encoding="utf-8", errors="replace")[:max_chars]


class ViewerHandler(BaseHTTPRequestHandler):
    reader: CrawlDataReader

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        query = parse_qs(urlsplit(self.path).query)
        try:
            if path == "/":
                self._html(render_home(self.reader))
            elif path == "/page":
                self._html(render_page_detail(self.reader, query.get("url", [""])[0]))
            elif path == "/advanced":
                self._html(render_advanced(self.reader, DEFAULT_QUERY, None, None))
            elif path == "/healthz":
                self._text("ok")
            else:
                self.send_error(HTTPStatus.NOT_FOUND, "Not found")
        except Exception as exc:  # pragma: no cover - last-resort UI error.
            self._html(render_error(exc), status=HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path != "/advanced":
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        length = int(self.headers.get("content-length", "0"))
        payload = self.rfile.read(length).decode("utf-8", errors="replace")
        form = parse_qs(payload)
        sql = form.get("sql", [DEFAULT_QUERY])[0]
        try:
            columns, rows = self.reader.run_query(sql)
            self._html(render_advanced(self.reader, sql, columns, rows))
        except Exception as exc:
            self._html(render_advanced(self.reader, sql, None, None, error=str(exc)), status=HTTPStatus.BAD_REQUEST)

    def log_message(self, format: str, *args: object) -> None:
        return

    def _html(self, body: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _text(self, body: str, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def run_server(config: ViewerConfig) -> None:
    if not config.db_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {config.db_path}")
    reader = CrawlDataReader(config.db_path, config.object_root)

    class ConfiguredViewerHandler(ViewerHandler):
        pass

    ConfiguredViewerHandler.reader = reader
    server = ThreadingHTTPServer((config.host, config.port), ConfiguredViewerHandler)
    print(f"Crawl data viewer running at http://{config.host}:{server.server_port}")
    print(f"SQLite: {config.db_path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping crawl data viewer")
    finally:
        server.server_close()


def render_home(reader: CrawlDataReader) -> str:
    summary = reader.summary()
    pages = reader.pages()
    failures = reader.recent_failures()
    state_rows = "".join(f"<tr><td>{esc(row['state'])}</td><td>{row['count']}</td></tr>" for row in summary["states"])
    failure_class_rows = "".join(f"<tr><td>{esc(row['failure_class'])}</td><td>{row['count']}</td></tr>" for row in summary["failures_by_class"])
    page_rows = "".join(
        "<tr>"
        f"<td><a href=\"/page?url={quote(row['url'])}\">{esc(row['title'] or row['url'])}</a><div class=\"muted\">{esc(row['url'])}</div></td>"
        f"<td>{esc(row['language'] or '')}</td>"
        f"<td>{'yes' if row['needs_render'] else 'no'}</td>"
        f"<td>{esc(row['created_at'])}</td>"
        "</tr>"
        for row in pages
    )
    failure_rows = "".join(
        "<tr>"
        f"<td>{esc(row['failure_class'])}</td>"
        f"<td>{esc(row['url'])}</td>"
        f"<td>{esc(row['message'])}</td>"
        f"<td>{esc(row['created_at'])}</td>"
        "</tr>"
        for row in failures
    )
    return layout(
        "Crawl Data",
        f"""
        <section class="summary">
          <div><strong>{summary['urls']}</strong><span>URLs</span></div>
          <div><strong>{summary['pages']}</strong><span>Pages</span></div>
          <div><strong>{summary['attempts']}</strong><span>Fetch Attempts</span></div>
          <div><strong>{summary['failures']}</strong><span>Failures</span></div>
          <div><strong>{summary['render_needed']}</strong><span>Render Signals</span></div>
          <div><strong>{summary['duplicates']}</strong><span>Duplicates</span></div>
        </section>
        <section class="grid">
          <div>
            <h2>URL States</h2>
            {table(['State', 'Count'], state_rows)}
          </div>
          <div>
            <h2>Failure Classes</h2>
            {table(['Class', 'Count'], failure_class_rows or '<tr><td colspan="2" class="muted">No failures</td></tr>')}
          </div>
        </section>
        <section>
          <div class="section-head">
            <h2>Recent Pages</h2>
            <a class="button" href="/advanced">Advanced SQL</a>
          </div>
          {table(['Page', 'Lang', 'Needs Render', 'Created'], page_rows or '<tr><td colspan="4" class="muted">No pages extracted yet</td></tr>')}
        </section>
        <section>
          <h2>Recent Failures</h2>
          {table(['Class', 'URL', 'Message', 'Created'], failure_rows or '<tr><td colspan="4" class="muted">No failures</td></tr>')}
        </section>
        """,
    )


def render_page_detail(reader: CrawlDataReader, url: str) -> str:
    decoded_url = unquote(url)
    row = reader.page(decoded_url)
    if row is None:
        return layout("Page Not Found", f"<p>No page found for <code>{esc(decoded_url)}</code>.</p>")
    text = reader.read_object_text(row["text_object_key"])
    links = _json_list(row["links_json"])
    metadata = _json_dict(row["metadata_json"])
    tokopedia_products = _json_list_of_dicts(row["tokopedia_products_json"])
    link_rows = "".join(f"<tr><td>{esc(item)}</td></tr>" for item in links[:100])
    metadata_rows = "".join(f"<tr><td>{esc(key)}</td><td>{esc(value)}</td></tr>" for key, value in metadata.items())
    tokopedia_rows = "".join(
        "<tr>"
        f"<td><a href=\"{esc(item.get('product_url', ''))}\">{esc(item.get('title') or item.get('product_url', ''))}</a></td>"
        f"<td>{esc(item.get('price_text') or '')}</td>"
        f"<td>{esc(item.get('location') or '')}</td>"
        f"<td>{esc(item.get('store_name') or '')}</td>"
        "</tr>"
        for item in tokopedia_products
    )
    return layout(
        row["title"] or "Page Detail",
        f"""
        <p><a href="/">Back to overview</a></p>
        <section>
          <h2>{esc(row['title'] or 'Untitled')}</h2>
          <dl>
            <dt>URL</dt><dd><a href="{esc(row['url'])}">{esc(row['url'])}</a></dd>
            <dt>Canonical</dt><dd>{esc(row['canonical_url'] or '')}</dd>
            <dt>Language</dt><dd>{esc(row['language'] or '')}</dd>
            <dt>Needs Render</dt><dd>{'yes' if row['needs_render'] else 'no'}</dd>
            <dt>Text Object</dt><dd><code>{esc(row['text_object_key'] or '')}</code></dd>
          </dl>
        </section>
        <section>
          <h2>Extracted Text</h2>
          <pre>{esc(text)}</pre>
        </section>
        <section class="grid">
          <div>
            <h2>Links</h2>
            {table(['URL'], link_rows or '<tr><td class="muted">No links</td></tr>')}
          </div>
          <div>
            <h2>Metadata</h2>
            {table(['Key', 'Value'], metadata_rows or '<tr><td colspan="2" class="muted">No metadata</td></tr>')}
          </div>
        </section>
        <section>
          <h2>Tokopedia Products</h2>
          {table(['Product', 'Price', 'Location', 'Store'], tokopedia_rows or '<tr><td colspan="4" class="muted">No Tokopedia product cards detected</td></tr>')}
        </section>
        """,
    )


def render_advanced(
    reader: CrawlDataReader,
    sql: str,
    columns: list[str] | None,
    rows: list[sqlite3.Row] | None,
    error: str | None = None,
) -> str:
    tables = _table_list(reader)
    table_links = " ".join(f"<button type=\"submit\" name=\"sql\" value=\"select * from {esc(name)} limit 50\">{esc(name)}</button>" for name in tables)
    result = ""
    if error:
        result = f"<p class=\"error\">{esc(error)}</p>"
    elif columns is not None and rows is not None:
        result_rows = "".join(
            "<tr>" + "".join(f"<td>{esc(_cell(row[column]))}</td>" for column in columns) + "</tr>"
            for row in rows
        )
        result = table(columns, result_rows or f"<tr><td colspan=\"{len(columns) or 1}\" class=\"muted\">No rows</td></tr>")
    return layout(
        "Advanced SQL",
        f"""
        <p><a href="/">Back to overview</a></p>
        <section>
          <h2>Query</h2>
          <form method="post" action="/advanced">
            <textarea name="sql" spellcheck="false">{esc(sql)}</textarea>
            <div class="toolbar">
              <button type="submit">Run Query</button>
            </div>
          </form>
          <p class="muted">Read-only queries only. Results are capped at 200 rows.</p>
        </section>
        <section>
          <h2>Tables</h2>
          <form method="post" action="/advanced" class="chips">{table_links}</form>
        </section>
        <section>
          <h2>Results</h2>
          {result or '<p class="muted">Run a query to see results.</p>'}
        </section>
        """,
    )


def render_error(exc: Exception) -> str:
    return layout("Error", f"<p class=\"error\">{esc(str(exc))}</p>")


def layout(title: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)}</title>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f6f7f9;
      --panel: #ffffff;
      --text: #1f2933;
      --muted: #667085;
      --line: #d6dae1;
      --accent: #166a5b;
      --accent-strong: #0f4f44;
      --danger: #b42318;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      color: var(--text);
      background: var(--bg);
    }}
    header {{
      background: var(--panel);
      border-bottom: 1px solid var(--line);
      padding: 18px 28px;
    }}
    main {{
      max-width: 1180px;
      margin: 0 auto;
      padding: 24px;
    }}
    h1 {{ margin: 0; font-size: 24px; }}
    h2 {{ margin: 0 0 12px; font-size: 18px; }}
    section {{
      margin-bottom: 22px;
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 18px;
    }}
    a {{ color: var(--accent-strong); }}
    .summary {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
      gap: 12px;
    }}
    .summary div {{
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 14px;
      background: #fbfcfd;
    }}
    .summary strong {{ display: block; font-size: 28px; }}
    .summary span, .muted {{ color: var(--muted); font-size: 13px; }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
      gap: 18px;
    }}
    .section-head {{
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: center;
      margin-bottom: 12px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 14px;
    }}
    th, td {{
      border-bottom: 1px solid var(--line);
      padding: 10px;
      text-align: left;
      vertical-align: top;
      overflow-wrap: anywhere;
    }}
    th {{ background: #f1f3f5; font-weight: 650; }}
    textarea {{
      width: 100%;
      min-height: 170px;
      resize: vertical;
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 14px;
      line-height: 1.45;
    }}
    button, .button {{
      display: inline-block;
      border: 0;
      border-radius: 8px;
      background: var(--accent);
      color: white;
      padding: 9px 12px;
      text-decoration: none;
      font: inherit;
      cursor: pointer;
    }}
    button:hover, .button:hover {{ background: var(--accent-strong); }}
    .toolbar {{ margin-top: 10px; }}
    .chips {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .chips button {{ background: #344054; }}
    dl {{
      display: grid;
      grid-template-columns: 130px 1fr;
      gap: 10px;
      margin: 0;
    }}
    dt {{ font-weight: 650; }}
    dd {{ margin: 0; overflow-wrap: anywhere; }}
    pre {{
      white-space: pre-wrap;
      overflow-wrap: anywhere;
      max-height: 520px;
      overflow: auto;
      background: #101828;
      color: #f9fafb;
      border-radius: 8px;
      padding: 14px;
      line-height: 1.45;
    }}
    .error {{ color: var(--danger); font-weight: 650; }}
  </style>
</head>
<body>
  <header><h1>{esc(title)}</h1></header>
  <main>{body}</main>
</body>
</html>"""


def table(columns: list[str], rows: str) -> str:
    header = "".join(f"<th>{esc(column)}</th>" for column in columns)
    return f"<table><thead><tr>{header}</tr></thead><tbody>{rows}</tbody></table>"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Browse crawler SQLite data in a local web UI.")
    parser.add_argument("--db", default=".crawl-data/crawler.sqlite3", help="Path to crawler.sqlite3.")
    parser.add_argument("--objects", default=".crawl-data/objects", help="Path to object storage root.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    run_server(ViewerConfig(db_path=Path(args.db), object_root=Path(args.objects), host=args.host, port=args.port))


def _scalar(connection: sqlite3.Connection, sql: str) -> int:
    return int(connection.execute(sql).fetchone()[0])


def _rows(connection: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    return list(connection.execute(sql, params).fetchall())


def _is_read_only_query(sql: str) -> bool:
    lowered = sql.lower().lstrip()
    if ";" in lowered.rstrip(";"):
        return False
    return any(lowered.startswith(prefix) for prefix in ALLOWED_QUERY_PREFIXES)


def _table_list(reader: CrawlDataReader) -> list[str]:
    with reader.connect() as connection:
        rows = connection.execute("select name from sqlite_master where type = 'table' order by name").fetchall()
        return [row["name"] for row in rows]


def _json_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [str(item) for item in payload] if isinstance(payload, list) else []


def _json_dict(raw: str | None) -> dict[str, str]:
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    if not isinstance(payload, dict):
        return {}
    return {str(key): str(value) for key, value in payload.items()}


def _json_list_of_dicts(raw: str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


if __name__ == "__main__":
    main()
