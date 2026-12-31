from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import yaml
from playwright.sync_api import (
    BrowserContext,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

from services.collector.db import (
    get_connection,
    hash_exists,
    persist_run_offers_atomic,
)
from services.collector.pdf_to_images import convert_pdf_to_images
from services.collector.vision_parser import parse_pages_with_vision

logger = logging.getLogger("collector")


def _root_dir() -> Path:
    env_root = os.getenv("APP_ROOT") or os.getenv("COLLECTOR_ROOT")
    if env_root:
        return Path(env_root)
    return Path("/app") if Path("/app/config").exists() else Path.cwd()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _looks_like_pdf_url(url: str) -> bool:
    low = url.lower()
    if "/_next/image" in low:
        return False
    return ".pdf" in low or "application/pdf" in low


def _is_pdf_bytes(data: bytes, content_type: str | None = None) -> bool:
    if data[:5] == b"%PDF-":
        return True
    ctype = (content_type or "").lower()
    return "application/pdf" in ctype and len(data) > 5


def _find_pdf_url_in_page(page: Page, fallback_text: str | None = None) -> str | None:
    base_url = page.url or ""

    if fallback_text:
        loc = page.get_by_text(fallback_text, exact=False).first
        if loc.count() > 0:
            for attr in ("href", "data-href", "data-url", "data-pdf", "onclick"):
                val = loc.get_attribute(attr)
                if val and _looks_like_pdf_url(val):
                    match = re.search(r"https?://[^\s\"')]+", val)
                    candidate = match.group(0) if match else val
                    return urljoin(base_url, candidate) if base_url else candidate

    found: list[str] = page.evaluate(
        """() => {
            const urls = [];
            for (const el of document.querySelectorAll('a, iframe, embed, object, [data-url], [data-href], [data-pdf]')) {
                for (const attr of ['href', 'src', 'data-url', 'data-href', 'data-pdf']) {
                    const v = el.getAttribute(attr);
                    if (v) {
                        const low = v.toLowerCase();
                        if (!low.includes('/_next/image') && (low.includes('.pdf') || low.includes('blob.core.windows.net'))) {
                            urls.push(v);
                        }
                    }
                }
            }
            return urls;
        }"""
    )
    for candidate in found:
        resolved = urljoin(base_url, candidate) if base_url else candidate
        if _looks_like_pdf_url(resolved) or "blob.core.windows.net" in resolved.lower():
            return resolved
    return None


def download_current_or_new_tab_pdf(
    context: BrowserContext,
    source_page: Page,
    destino: Path,
    timeout_ms: int,
    fallback_text: str | None = None,
    captured_pdf_urls: list[str] | None = None,
    pending_download: Any = None,
) -> str:
    pages = context.pages
    target_page = pages[-1] if pages else source_page
    try:
        target_page.wait_for_load_state("domcontentloaded", timeout=min(timeout_ms, 15000))
    except PlaywrightTimeoutError:
        pass

    if pending_download is not None:
        destino.parent.mkdir(parents=True, exist_ok=True)
        pending_download.save_as(str(destino))
        data = destino.read_bytes()
        if data[:5] == b"%PDF-":
            return pending_download.url or target_page.url

    candidates: list[str] = []
    for u in reversed(captured_pdf_urls or []):
        if u not in candidates:
            candidates.append(u)
    if target_page.url and target_page.url not in candidates:
        candidates.append(target_page.url)
    found = _find_pdf_url_in_page(target_page, fallback_text) or _find_pdf_url_in_page(
        source_page, fallback_text
    )
    if found and found not in candidates:
        candidates.insert(0, found)

    for pdf_url in candidates:
        if "/_next/image" in pdf_url.lower():
            continue
        resp = target_page.request.get(pdf_url, timeout=timeout_ms)
        if not resp.ok:
            continue
        body = resp.body()
        ctype = (resp.headers or {}).get("content-type", "")
        if _is_pdf_bytes(body, ctype):
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(body)
            return pdf_url

    raise RuntimeError(
        f"Não foi possível obter um PDF válido para {destino} (URL atual: {target_page.url})"
    )


def _save_debug_snapshot(
    page: Page,
    mercado_id: str,
    step_idx: int,
    action: str,
    exc: Exception,
    root_dir: Path,
) -> None:
    debug_dir = root_dir / "storage" / "raw" / mercado_id / "debug"
    debug_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    prefix = f"{ts}_step{step_idx}_{action}"
    try:
        page.screenshot(path=str(debug_dir / f"{prefix}.png"), full_page=True)
    except Exception:
        pass
    try:
        (debug_dir / f"{prefix}.html").write_text(page.content(), encoding="utf-8")
    except Exception:
        pass
    try:
        (debug_dir / f"{prefix}.txt").write_text(
            f"url={page.url}\nerror={type(exc).__name__}: {exc}\n",
            encoding="utf-8",
        )
    except Exception:
        pass


def load_market_config(mercado_id: str, root_dir: Path | None = None) -> dict[str, Any]:
    base = root_dir or _root_dir()
    cfg_path = base / "config" / "supermercados" / f"{mercado_id}.yaml"
    if not cfg_path.exists():
        raise FileNotFoundError(f"Configuração não encontrada: {cfg_path}")
    data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    data.setdefault("id", mercado_id)
    return data


def list_active_markets(root_dir: Path | None = None) -> list[str]:
    base = root_dir or _root_dir()
    cfg_dir = base / "config" / "supermercados"
    ids: list[str] = []
    for path in sorted(cfg_dir.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if data.get("ativo", True):
            ids.append(str(data.get("id") or path.stem))
    return ids


def run_collector(
    mercado_id: str,
    dry_run: bool = False,
    force: bool = False,
    config_dir: Path | str | None = None,
    root_dir: Path | str | None = None,
) -> dict[str, Any]:
    if root_dir is not None:
        resolved_root = Path(root_dir)
    elif config_dir is not None:
        cfg_path = Path(config_dir)
        if cfg_path.name == "supermercados":
            resolved_root = cfg_path.parent.parent
        elif cfg_path.name == "config":
            resolved_root = cfg_path.parent
        else:
            resolved_root = cfg_path
    else:
        resolved_root = _root_dir()

    cfg = load_market_config(mercado_id, resolved_root)
    fetcher = cfg.get("fetcher") or {}
    url_inicial = fetcher["url_inicial"]
    timeout_s = int(fetcher.get("timeout_s", 45))
    timeout_ms = timeout_s * 1000
    steps = fetcher.get("steps") or []

    logger.info(
        "[%s] Iniciando coleta (dry_run=%s, force=%s) em %s",
        mercado_id,
        dry_run,
        force,
        url_inicial,
    )

    captured_pdf_urls: list[str] = []
    extracted: dict[str, Any] = {}
    last_clicked_text: str | None = None
    pdf_path: Path | None = None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            accept_downloads=True,
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        page = context.new_page()
        page.set_default_timeout(timeout_ms)

        def on_response(response: Any) -> None:
            try:
                url = response.url
                ctype = (response.headers or {}).get("content-type", "")
                if _looks_like_pdf_url(url) or "application/pdf" in ctype.lower():
                    if url not in captured_pdf_urls:
                        captured_pdf_urls.append(url)
            except Exception:
                pass

        context.on("response", on_response)

        try:
            page.goto(url_inicial, wait_until="domcontentloaded", timeout=timeout_ms)

            for idx, step in enumerate(steps, start=1):
                action = step.get("action")
                logger.info("[%s] Step %d/%d: %s", mercado_id, idx, len(steps), action)
                try:
                    if action == "wait_for_load":
                        state = step.get("state", "networkidle")
                        try:
                            page.wait_for_load_state(state, timeout=min(timeout_ms, 20000))
                        except PlaywrightTimeoutError:
                            page.wait_for_timeout(1500)

                    elif action == "select_location_if_modal":
                        region_text = step.get("region_text", "BELO HORIZONTE - (MG)")
                        optional = bool(step.get("optional", True))

                        campo = page.locator(
                            'input[aria-label="Campo para selecionar cidade ou região"], input#search'
                        ).first
                        if campo.count() == 0:
                            modal = page.locator('[role="dialog"], form').filter(
                                has_text="Selecione uma região"
                            )
                            if modal.count() == 0:
                                if optional:
                                    logger.info(
                                        "[%s] Modal de região não encontrado, seguindo",
                                        mercado_id,
                                    )
                                    continue
                                raise RuntimeError("Modal de região não encontrado")
                            campo = modal.locator("input, [role='combobox']").first

                        campo.click(timeout=timeout_ms)
                        clear_btn = page.locator(
                            'button[aria-label*="limpar" i], [class*="clear"], [class*="close"]'
                        )
                        if clear_btn.count() > 0:
                            try:
                                clear_btn.first.click(timeout=2000)
                            except Exception:
                                pass
                        campo.press("Control+a")
                        campo.press("Meta+a")
                        campo.press("Backspace")
                        campo.type("BELO HORIZONTE", delay=80)

                        options_loc = page.locator(
                            '[role="listbox"] [role="option"], [role="listbox"] [class*="option"]'
                        )

                        matched = False
                        for _ in range(40):
                            labels = [
                                (options_loc.nth(i).inner_text() or "").strip()
                                for i in range(min(options_loc.count(), 15))
                            ]
                            if any("belo horizonte" in lbl.lower() for lbl in labels):
                                matched = True
                                break
                            page.wait_for_timeout(250)

                        labels = [
                            (options_loc.nth(i).inner_text() or "").strip()
                            for i in range(min(options_loc.count(), 15))
                        ]
                        logger.info("[%s] Opções no autocomplete: %s", mercado_id, labels)

                        target_idx = None
                        for i, lbl in enumerate(labels):
                            if lbl.lower() == region_text.lower():
                                target_idx = i
                                break
                        if target_idx is None:
                            for i, lbl in enumerate(labels):
                                if "belo horizonte" in lbl.lower():
                                    target_idx = i
                                    break

                        if not matched or target_idx is None:
                            if optional:
                                logger.warning(
                                    "[%s] Opção '%s' não encontrada; tentando prosseguir",
                                    mercado_id,
                                    region_text,
                                )
                                continue
                            raise RuntimeError(
                                f"Opção '{region_text}' não encontrada no autocomplete"
                            )

                        chosen = options_loc.nth(target_idx)
                        chosen.scroll_into_view_if_needed(timeout=timeout_ms)
                        chosen.click(timeout=timeout_ms)
                        page.wait_for_timeout(300)

                        listbox = page.locator('[role="listbox"]').first
                        if listbox.count() > 0 and listbox.is_visible():
                            page.keyboard.press("Escape")
                            page.wait_for_timeout(300)

                    elif action == "click_by_selector":
                        selector = step["selector"]
                        optional = bool(step.get("optional", False))
                        wait_after_ms = int(step.get("wait_after_ms", 1000))
                        locator = page.locator(selector)
                        if locator.count() == 0:
                            if optional:
                                logger.info(
                                    "[%s] Seletor opcional '%s' não encontrado, seguindo",
                                    mercado_id,
                                    selector,
                                )
                                continue
                            raise RuntimeError(f"Seletor não encontrado: {selector}")
                        btn = locator.first
                        btn.wait_for(state="visible", timeout=min(timeout_ms, 10000))
                        btn.scroll_into_view_if_needed(timeout=timeout_ms)
                        try:
                            btn.click(timeout=min(timeout_ms, 10000))
                        except PlaywrightTimeoutError:
                            page.keyboard.press("Escape")
                            page.wait_for_timeout(200)
                            btn.click(force=True, timeout=min(timeout_ms, 10000))
                        if wait_after_ms > 0:
                            page.wait_for_timeout(wait_after_ms)

                    elif action == "extract_text_regex":
                        campo = step["campo"]
                        pattern = step["pattern"]
                        body_text = page.inner_text("body")
                        match = re.search(pattern, body_text)
                        valor = match.group(0).strip() if match else None
                        extracted[campo] = valor
                        logger.info("[%s] %s = %s", mercado_id, campo, valor)

                    elif action == "click_by_text":
                        text = step["text"]
                        optional = bool(step.get("optional", False))
                        last_clicked_text = text
                        escopo = step.get("escopo")
                        expect_popup = bool(step.get("expect_popup", False))
                        locator = (
                            page.locator(escopo).get_by_text(text, exact=False)
                            if escopo
                            else page.get_by_text(text, exact=False)
                        )
                        if optional and locator.count() == 0:
                            logger.info(
                                "[%s] Step opcional '%s' não encontrado, seguindo",
                                mercado_id,
                                text,
                            )
                            continue
                        captured_download = None
                        try:
                            with page.expect_download(timeout=min(timeout_ms, 8000)) as dl_info:
                                if expect_popup:
                                    try:
                                        with context.expect_page(
                                            timeout=min(timeout_ms, 8000)
                                        ) as popup_info:
                                            locator.first.click(timeout=timeout_ms)
                                        popup = popup_info.value
                                        popup.wait_for_load_state(
                                            "domcontentloaded", timeout=min(timeout_ms, 15000)
                                        )
                                    except PlaywrightTimeoutError:
                                        page.wait_for_timeout(1500)
                                else:
                                    locator.first.click(timeout=timeout_ms)
                                    page.wait_for_timeout(1500)
                            captured_download = dl_info.value
                        except PlaywrightTimeoutError:
                            captured_download = None
                        extracted["pending_download"] = captured_download

                    elif action == "goto_if_not_contains":
                        needle = step["contains"]
                        target_url = step["url"]
                        if needle not in (page.url or ""):
                            page.goto(
                                target_url,
                                wait_until="domcontentloaded",
                                timeout=timeout_ms,
                            )

                    elif action == "download_current_or_new_tab_pdf":
                        destino = resolved_root / step["destino"]
                        pdf_url = download_current_or_new_tab_pdf(
                            context=context,
                            source_page=page,
                            destino=destino,
                            timeout_ms=timeout_ms,
                            fallback_text=step.get("fallback_text", last_clicked_text),
                            captured_pdf_urls=captured_pdf_urls,
                            pending_download=extracted.pop("pending_download", None),
                        )
                        pdf_path = destino
                        extracted["pdf_url"] = pdf_url
                        logger.info(
                            "[%s] PDF baixado de %s para %s", mercado_id, pdf_url, destino
                        )

                    elif action == "download_google_drive_pdf":
                        destino = resolved_root / step["destino"]
                        destino.parent.mkdir(parents=True, exist_ok=True)
                        drive_url = page.evaluate(
                            """() => {
                                for (const a of document.querySelectorAll('a[href*="drive.google.com"]')) {
                                    return a.href;
                                }
                                return null;
                            }"""
                        )
                        if not drive_url:
                            raise RuntimeError("Link do Google Drive não encontrado na página")
                        match = re.search(r"/file/d/([a-zA-Z0-9_-]+)", drive_url)
                        if not match:
                            raise RuntimeError(f"ID do Drive inválido: {drive_url}")
                        file_id = match.group(1)
                        dl_url = f"https://drive.google.com/uc?export=download&id={file_id}"
                        resp = page.request.get(dl_url, timeout=timeout_ms)
                        if not resp.ok:
                            raise RuntimeError(f"Falha ao baixar PDF do Drive: HTTP {resp.status}")
                        body = resp.body()
                        if not _is_pdf_bytes(body, (resp.headers or {}).get("content-type")):
                            raise RuntimeError("Resposta do Drive não é um PDF válido")
                        destino.write_bytes(body)
                        pdf_path = destino
                        extracted["pdf_url"] = drive_url
                        logger.info("[%s] PDF do Drive salvo em %s (%s)", mercado_id, destino, drive_url)

                    else:
                        raise ValueError(f"Ação desconhecida no YAML: {action}")
                except Exception as exc:
                    _save_debug_snapshot(page, mercado_id, idx, str(action), exc, resolved_root)
                    raise
        finally:
            browser.close()

    if pdf_path is None or not pdf_path.exists():
        raise RuntimeError(f"[{mercado_id}] Nenhum PDF foi salvo")

    pdf_sha256 = _sha256_file(pdf_path)
    manifest_path = pdf_path.parent / "manifest.json"

    if not dry_run and not force:
        with get_connection() as conn:
            if hash_exists(conn, mercado_id, pdf_sha256):
                logger.info(
                    "[%s] PDF já processado (pdf_sha256=%s...), pulando Vision e persistência",
                    mercado_id,
                    pdf_sha256[:12],
                )
                manifest = {
                    "mercado_id": mercado_id,
                    "collected_at": datetime.now(timezone.utc).isoformat(),
                    "url_inicial": url_inicial,
                    "pdf_url": extracted.get("pdf_url"),
                    "pdf_path": str(pdf_path),
                    "pdf_sha256": pdf_sha256,
                    "validade_texto": extracted.get("validade_texto"),
                    "skipped": True,
                }
                manifest_path.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                return manifest

    pages_dir = pdf_path.parent / "pages"
    image_paths = convert_pdf_to_images(pdf_path, pages_dir)
    logger.info("[%s] %d página(s) convertida(s) em PNG", mercado_id, len(image_paths))

    vision_result = parse_pages_with_vision(image_paths, mercado_id=mercado_id)
    retries = 0
    if isinstance(vision_result, dict):
        offers = vision_result.get("offers") or []
        retries = int(vision_result.get("retries") or 0)
        if not extracted.get("validade_texto") and vision_result.get("validade_texto"):
            extracted["validade_texto"] = vision_result["validade_texto"]
    else:
        offers = vision_result or []
    logger.info(
        "[%s] Vision extraiu %d oferta(s) (retries=%d)",
        mercado_id,
        len(offers),
        retries,
    )

    manifest = {
        "mercado_id": mercado_id,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "url_inicial": url_inicial,
        "pdf_url": extracted.get("pdf_url"),
        "pdf_path": str(pdf_path),
        "pdf_sha256": pdf_sha256,
        "page_count": len(image_paths),
        "validade_texto": extracted.get("validade_texto"),
        "offers_count": len(offers),
        "retries": retries,
        "skipped": False,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("[%s] manifest.json salvo em %s", mercado_id, manifest_path)

    if dry_run:
        return manifest

    result = persist_run_offers_atomic(
        mercado_id=mercado_id,
        offers=offers,
        validade_texto=extracted.get("validade_texto"),
        pdf_path=str(pdf_path),
        pdf_sha256=pdf_sha256,
        page_count=len(image_paths),
        retries=retries,
        force=force,
        cfg=cfg,
    )
    manifest.update(result)
    logger.info(
        "[%s] Persistência: run_id=%s status=%s skipped=%s offers=%s review=%s",
        mercado_id,
        manifest.get("run_id"),
        manifest.get("status"),
        manifest.get("skipped"),
        manifest.get("offers_count"),
        manifest.get("review_count"),
    )
    return manifest

