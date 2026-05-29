#!/usr/bin/env python3
"""
MinerU PDF-to-Markdown converter.

Supports two API modes:
  - Precise API (token required, ≤200MB/600pages, vlm/pipeline models)
  - Agent Lightweight API (no token, ≤10MB/20pages, pipeline only)

Usage:
  python mineru_pdf_to_md.py --input paper.pdf --output ./output --token YOUR_TOKEN
  python mineru_pdf_to_md.py --input https://example.com/paper.pdf --output ./output --api agent
"""

import argparse
import io
import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import requests

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
PRECISE_BASE = "https://mineru.net/api/v4"
AGENT_BASE = "https://mineru.net/api/v1/agent"

DEFAULT_TIMEOUT = 600  # seconds
POLL_INTERVAL = 5  # seconds between status checks


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def is_url(s: str) -> bool:
    """Check if a string looks like a URL."""
    return bool(re.match(r"https?://", s, re.IGNORECASE))


def file_size_mb(path: str) -> float:
    return os.path.getsize(path) / (1024 * 1024)


def sanitize_filename(name: str) -> str:
    """Turn a PDF filename into a safe markdown filename."""
    stem = Path(name).stem
    # Replace non-alphanumeric (keeping CJK, hyphens, underscores) with underscore
    safe = re.sub(r"[^\w\u4e00-\u9fff\-]", "_", stem)
    return safe.strip("_") or "output"


# ---------------------------------------------------------------------------
# Precise API
# ---------------------------------------------------------------------------

class PreciseAPI:
    """MinerU Precise (v4) API wrapper."""

    def __init__(self, token: str):
        self.token = token
        self.headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        }

    # -- submit by URL --
    def submit_url(self, url: str, model: str = "vlm", language: str = "ch",
                   enable_ocr: bool = False, enable_table: bool = True,
                   enable_formula: bool = True, page_ranges: str = None) -> str:
        """Submit a URL for parsing. Returns task_id."""
        payload = {
            "url": url,
            "model_version": model,
            "language": language,
            "is_ocr": enable_ocr,
            "enable_table": enable_table,
            "enable_formula": enable_formula,
        }
        if page_ranges:
            payload["page_ranges"] = page_ranges

        resp = requests.post(f"{PRECISE_BASE}/extract/task",
                             headers=self.headers, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"MinerU API error: {data.get('msg')} (code={data.get('code')})")
        return data["data"]["task_id"]

    # -- submit by local file (batch upload) --
    def submit_file(self, file_path: str, model: str = "vlm", language: str = "ch",
                    enable_ocr: bool = False, enable_table: bool = True,
                    enable_formula: bool = True, page_ranges: str = None) -> tuple:
        """Upload a local file. Returns (batch_id, task-like identifier)."""
        filename = os.path.basename(file_path)
        file_entry = {"name": filename}
        if page_ranges:
            file_entry["page_ranges"] = page_ranges

        payload = {
            "files": [file_entry],
            "model_version": model,
            "language": language,
            "enable_formula": enable_formula,
            "enable_table": enable_table,
        }

        resp = requests.post(f"{PRECISE_BASE}/file-urls/batch",
                             headers=self.headers, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"MinerU batch API error: {data.get('msg')}")

        batch_id = data["data"]["batch_id"]
        upload_url = data["data"]["file_urls"][0]

        # PUT upload
        print(f"  Uploading {filename} ({file_size_mb(file_path):.1f} MB) ...")
        with open(file_path, "rb") as f:
            put_resp = requests.put(upload_url, data=f, timeout=120)
        if put_resp.status_code not in (200, 201):
            raise RuntimeError(f"File upload failed: HTTP {put_resp.status_code}")
        print("  Upload complete.")
        return batch_id

    # -- poll single task --
    def poll_task(self, task_id: str, timeout: int = DEFAULT_TIMEOUT) -> dict:
        """Poll until task completes. Returns result dict with full_zip_url."""
        start = time.time()
        while time.time() - start < timeout:
            resp = requests.get(f"{PRECISE_BASE}/extract/task/{task_id}",
                                headers=self.headers, timeout=30)
            resp.raise_for_status()
            result = resp.json()["data"]
            state = result.get("state", "")
            elapsed = int(time.time() - start)

            if state == "done":
                print(f"  [{elapsed}s] Parsing complete.")
                return result
            elif state == "failed":
                raise RuntimeError(f"Parsing failed: {result.get('err_msg', 'unknown')}")
            else:
                progress = result.get("extract_progress", {})
                pages_done = progress.get("extracted_pages", "?")
                pages_total = progress.get("total_pages", "?")
                status_msg = {
                    "pending": "Queued",
                    "running": f"Parsing ({pages_done}/{pages_total} pages)",
                    "converting": "Converting formats",
                }.get(state, state)
                print(f"  [{elapsed}s] {status_msg} ...")
            time.sleep(POLL_INTERVAL)

        raise TimeoutError(f"Task {task_id} did not complete within {timeout}s")

    # -- poll batch --
    def poll_batch(self, batch_id: str, timeout: int = DEFAULT_TIMEOUT) -> list:
        """Poll batch until all tasks complete. Returns list of result dicts."""
        start = time.time()
        while time.time() - start < timeout:
            resp = requests.get(f"{PRECISE_BASE}/extract-results/batch/{batch_id}",
                                headers=self.headers, timeout=30)
            resp.raise_for_status()
            data = resp.json()["data"]
            results = data.get("extract_result", [])
            elapsed = int(time.time() - start)

            all_done = all(r.get("state") in ("done", "failed") for r in results)
            if all_done:
                print(f"  [{elapsed}s] All tasks finished.")
                return results

            for r in results:
                state = r.get("state", "")
                fname = r.get("file_name", "?")
                if state == "running":
                    prog = r.get("extract_progress", {})
                    print(f"  [{elapsed}s] {fname}: parsing ({prog.get('extracted_pages','?')}/{prog.get('total_pages','?')} pages)")
                elif state not in ("done", "failed"):
                    print(f"  [{elapsed}s] {fname}: {state}")

            time.sleep(POLL_INTERVAL)

        raise TimeoutError(f"Batch {batch_id} did not complete within {timeout}s")


# ---------------------------------------------------------------------------
# Agent Lightweight API
# ---------------------------------------------------------------------------

class AgentAPI:
    """MinerU Agent Lightweight API wrapper (no token needed)."""

    # -- submit by URL --
    def submit_url(self, url: str, language: str = "ch",
                   enable_table: bool = True, enable_formula: bool = True,
                   enable_ocr: bool = False, page_range: str = None) -> str:
        payload = {
            "url": url,
            "language": language,
            "enable_table": enable_table,
            "enable_formula": enable_formula,
            "is_ocr": enable_ocr,
        }
        if page_range:
            payload["page_range"] = page_range

        resp = requests.post(f"{AGENT_BASE}/parse/url", json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"Agent API error: {data.get('msg')}")
        return data["data"]["task_id"]

    # -- submit by local file (signed upload) --
    def submit_file(self, file_path: str, language: str = "ch",
                    enable_table: bool = True, enable_formula: bool = True,
                    enable_ocr: bool = False, page_range: str = None) -> str:
        filename = os.path.basename(file_path)
        payload = {
            "file_name": filename,
            "language": language,
            "enable_table": enable_table,
            "enable_formula": enable_formula,
            "is_ocr": enable_ocr,
        }
        if page_range:
            payload["page_range"] = page_range

        resp = requests.post(f"{AGENT_BASE}/parse/file", json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"Agent file API error: {data.get('msg')}")

        task_id = data["data"]["task_id"]
        file_url = data["data"]["file_url"]

        # PUT upload
        print(f"  Uploading {filename} ({file_size_mb(file_path):.1f} MB) ...")
        with open(file_path, "rb") as f:
            put_resp = requests.put(file_url, data=f, timeout=120)
        if put_resp.status_code not in (200, 201):
            raise RuntimeError(f"File upload failed: HTTP {put_resp.status_code}")
        print("  Upload complete.")
        return task_id

    # -- poll --
    def poll_task(self, task_id: str, timeout: int = DEFAULT_TIMEOUT) -> dict:
        """Poll until done. Returns dict with markdown_url."""
        start = time.time()
        while time.time() - start < timeout:
            resp = requests.get(f"{AGENT_BASE}/parse/{task_id}", timeout=30)
            resp.raise_for_status()
            result = resp.json()["data"]
            state = result.get("state", "")
            elapsed = int(time.time() - start)

            if state == "done":
                print(f"  [{elapsed}s] Parsing complete.")
                return result
            elif state == "failed":
                err = result.get("err_msg", "unknown")
                err_code = result.get("err_code", "")
                raise RuntimeError(f"Parsing failed (code={err_code}): {err}")
            else:
                labels = {
                    "waiting-file": "Waiting for file upload",
                    "uploading": "Downloading file",
                    "pending": "Queued",
                    "running": "Parsing",
                }
                print(f"  [{elapsed}s] {labels.get(state, state)} ...")
            time.sleep(POLL_INTERVAL)

        raise TimeoutError(f"Task {task_id} did not complete within {timeout}s")


# ---------------------------------------------------------------------------
# Download & extract results
# ---------------------------------------------------------------------------

def download_markdown_from_url(markdown_url: str) -> str:
    """Download raw markdown content from a CDN URL."""
    resp = requests.get(markdown_url, timeout=60)
    resp.raise_for_status()
    return resp.text


def download_and_extract_zip(zip_url: str, extract_to: str) -> str:
    """Download zip, extract, return path to full.md."""
    print(f"  Downloading result zip ...")
    resp = requests.get(zip_url, timeout=120)
    resp.raise_for_status()

    os.makedirs(extract_to, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        zf.extractall(extract_to)

    # Find full.md in the extracted content
    for root, dirs, files in os.walk(extract_to):
        for f in files:
            if f == "full.md":
                return os.path.join(root, f)

    # Fallback: look for any .md file
    for root, dirs, files in os.walk(extract_to):
        for f in files:
            if f.endswith(".md"):
                return os.path.join(root, f)

    raise FileNotFoundError("No markdown file found in the extracted zip.")


# ---------------------------------------------------------------------------
# Main logic
# ---------------------------------------------------------------------------

def auto_select_api(input_path: str, token: str = None) -> str:
    """Decide which API to use based on file size and token availability."""
    if token:
        return "precise"

    if is_url(input_path):
        # Can't check size of remote file easily; default to agent
        return "agent"

    size_mb = file_size_mb(input_path)
    if size_mb > 10:
        return "precise"  # caller must ensure token is provided
    return "agent"


def run(args):
    input_path = args.input
    output_dir = args.output or "."
    token = args.token or os.environ.get("MINERU_API_TOKEN", "")
    model = args.model or "vlm"
    language = args.language or "ch"
    enable_ocr = args.enable_ocr
    timeout = args.timeout or DEFAULT_TIMEOUT
    page_range = args.page_range
    api_mode = args.api

    os.makedirs(output_dir, exist_ok=True)

    # Auto-select API if not forced
    if not api_mode:
        api_mode = auto_select_api(input_path, token)
        print(f"Auto-selected API mode: {api_mode}")

    if api_mode == "precise" and not token:
        print("ERROR: Precise API requires a token. Set --token or MINERU_API_TOKEN env var.")
        print("       Or use --api agent for files ≤10MB / ≤20 pages.")
        sys.exit(1)

    # Determine output filename
    if is_url(input_path):
        url_path = urlparse(input_path).path
        base_name = sanitize_filename(os.path.basename(url_path) or "paper")
    else:
        base_name = sanitize_filename(os.path.basename(input_path))

    md_output_path = os.path.join(output_dir, f"{base_name}.md")

    print(f"Input:    {input_path}")
    print(f"Output:   {md_output_path}")
    print(f"API:      {api_mode}")
    if api_mode == "precise":
        print(f"Model:    {model}")
    print(f"Language: {language}")
    print()

    # ---- Precise API ----
    if api_mode == "precise":
        api = PreciseAPI(token)

        if is_url(input_path):
            print("Submitting URL to Precise API ...")
            task_id = api.submit_url(
                url=input_path, model=model, language=language,
                enable_ocr=enable_ocr, page_ranges=page_range,
            )
            print(f"  task_id: {task_id}")
            result = api.poll_task(task_id, timeout=timeout)
            zip_url = result.get("full_zip_url")
        else:
            print("Uploading file to Precise API ...")
            batch_id = api.submit_file(
                file_path=input_path, model=model, language=language,
                enable_ocr=enable_ocr, page_ranges=page_range,
            )
            print(f"  batch_id: {batch_id}")
            results = api.poll_batch(batch_id, timeout=timeout)
            if not results:
                raise RuntimeError("No results returned from batch.")
            r = results[0]
            if r.get("state") == "failed":
                raise RuntimeError(f"Parsing failed: {r.get('err_msg')}")
            zip_url = r.get("full_zip_url")

        # Download and extract zip
        extract_dir = os.path.join(output_dir, f"{base_name}_mineru_raw")
        md_source = download_and_extract_zip(zip_url, extract_dir)
        print(f"  Extracted to: {extract_dir}")

        # Copy full.md to final output
        import shutil
        shutil.copy2(md_source, md_output_path)

    # ---- Agent Lightweight API ----
    elif api_mode == "agent":
        api = AgentAPI()

        if is_url(input_path):
            print("Submitting URL to Agent API ...")
            task_id = api.submit_url(
                url=input_path, language=language,
                enable_ocr=enable_ocr, page_range=page_range,
            )
        else:
            print("Uploading file to Agent API ...")
            task_id = api.submit_file(
                file_path=input_path, language=language,
                enable_ocr=enable_ocr, page_range=page_range,
            )

        print(f"  task_id: {task_id}")
        result = api.poll_task(task_id, timeout=timeout)
        markdown_url = result.get("markdown_url")

        if not markdown_url:
            raise RuntimeError("No markdown_url in response.")

        md_content = download_markdown_from_url(markdown_url)
        with open(md_output_path, "w", encoding="utf-8") as f:
            f.write(md_content)

    print(f"\n{'='*60}")
    print(f"SUCCESS: Markdown saved to {md_output_path}")
    print(f"{'='*60}")

    # Print preview
    with open(md_output_path, "r", encoding="utf-8") as f:
        lines = f.readlines()
    preview_lines = min(30, len(lines))
    print(f"\n--- Preview (first {preview_lines} lines) ---")
    for line in lines[:preview_lines]:
        print(line, end="")
    if len(lines) > preview_lines:
        print(f"\n... ({len(lines) - preview_lines} more lines)")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Convert PDF to Markdown using MinerU API",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Using Agent API (no token, small files):
  python mineru_pdf_to_md.py --input paper.pdf --output ./out

  # Using Precise API with vlm model:
  python mineru_pdf_to_md.py --input paper.pdf --output ./out --token YOUR_TOKEN --model vlm

  # Parse a remote PDF by URL:
  python mineru_pdf_to_md.py --input https://example.com/paper.pdf --output ./out --api agent

  # Parse specific pages only:
  python mineru_pdf_to_md.py --input paper.pdf --output ./out --page-range 1-10
        """,
    )
    parser.add_argument("--input", "-i", required=True,
                        help="Path to local PDF file or a URL to a remote PDF")
    parser.add_argument("--output", "-o", default=".",
                        help="Output directory (default: current directory)")
    parser.add_argument("--token", "-t", default=None,
                        help="MinerU API token (or set MINERU_API_TOKEN env var)")
    parser.add_argument("--model", "-m", default="vlm", choices=["vlm", "pipeline"],
                        help="Model version for Precise API (default: vlm)")
    parser.add_argument("--language", "-l", default="ch",
                        help="Document language (default: ch). Common: ch, en, japan, korean")
    parser.add_argument("--enable-ocr", action="store_true",
                        help="Enable OCR for scanned documents")
    parser.add_argument("--api", choices=["precise", "agent"], default=None,
                        help="Force API mode. Auto-detected if omitted")
    parser.add_argument("--page-range", default=None,
                        help="Page range to parse, e.g. '1-10' or '2,4-6'")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help=f"Max seconds to wait for parsing (default: {DEFAULT_TIMEOUT})")

    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
