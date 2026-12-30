"""Robo que liga o DEX no Google Colab sozinho.

Roda no GitHub Actions (Ubuntu, com xvfb). Le a sessao Google do secret
GOOGLE_STATE (storage_state do Playwright), abre o notebook DEX_Colab.ipynb
e clica em Runtime > Run all. Depois monitora o hub do site ate o DEX subir
e mantem a sessao viva enquanto o job durar.

Na queda do DEX ele recarrega o notebook e manda rodar de novo.
"""
import json, os, sys, time, tempfile, urllib.request, urllib.error
from pathlib import Path

from playwright.sync_api import sync_playwright

SITE = "https://dex-pietr.netlify.app"
NOTEBOOK = os.environ.get("NOTEBOOK_URL") or "https://colab.research.google.com/github/DouglasPietro/dex-colab/blob/main/DEX_Colab.ipynb"
DURACAO_MAX = int(os.environ.get("DEX_DURACAO_MIN", "340")) * 60  # 5h40 (limite do job e 6h)
ESPERA_INICIAL = int(os.environ.get("DEX_ESPERA_MIN", "20")) * 60


def log(msg):
    print(time.strftime("[%H:%M:%S]"), msg, flush=True)


def hub():
    try:
        req = urllib.request.Request(SITE + "/api/hub", headers={"User-Agent": "dex-robo"})
        with urllib.request.urlopen(req, timeout=20) as r:
            d = json.load(r)
        return (d.get("api_url") or "").rstrip("/")
    except Exception:
        return ""


def vivo(api_url):
    if not api_url:
        return False
    try:
        req = urllib.request.Request(api_url + "/health", headers={"User-Agent": "dex-robo"})
        with urllib.request.urlopen(req, timeout=25) as r:
            return r.status == 200
    except Exception:
        return False


def estado_atual():
    url = hub()
    return url, vivo(url)


def pagar_estado(ctx):
    st = os.environ.get("GOOGLE_STATE", "")
    tmp = Path(tempfile.mkdtemp(prefix="dex_google_")) / "state.json"
    if st.strip().startswith("{"):
        tmp.write_text(st, encoding="utf-8")
    else:
        p = Path(st)
        if not p.exists():
            raise SystemExit("Sem GOOGLE_STATE (secret da sessao Google) — nao da para ligar o Colab.")
        tmp.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    return ctx.new_context(storage_state=str(tmp), locale="pt-BR", timezone_id="America/Sao_Paulo",
                           viewport={"width": 1366, "height": 900})


def fechar_dialogos(page):
    for txt in ("Run anyway", "Executar mesmo assim", "OK", "Entendi", "Got it"):
        try:
            b = page.locator(f"button:has-text('{txt}')").first
            if b.count() and b.is_visible():
                b.click(timeout=2000)
        except Exception:
            pass


def run_all(page):
    """Clica em Runtime > Run all; usa atalho se o menu nao aparecer."""
    page.bring_to_front()
    # espera o editor do Colab carregar
    try:
        page.wait_for_selector("colab-run-button, #runtime-menu-button, .notebook-content, #top-toolbar", timeout=90000)
    except Exception:
        log("editor do Colab nao apareceu; tentando mesmo assim")
    page.wait_for_timeout(4000)
    fechar_dialogos(page)

    feito = False
    # 1) menu Runtime
    for sel in ("#runtime-menu-button", "button:has-text('Runtime')", "button:has-text('Ambiente de execução')"):
        try:
            b = page.locator(sel).first
            if b.count() and b.is_visible():
                b.click(timeout=5000)
                page.wait_for_timeout(1500)
                for item in ("#run-all-menu-item", "text=Run all", "text=Executar tudo"):
                    it = page.locator(item).first
                    if it.count() and it.is_visible():
                        it.click(timeout=5000)
                        feito = True
                        break
                if feito:
                    break
                page.keyboard.press("Escape")
        except Exception:
            pass
    # 2) atalho de teclado (Ctrl+F9 = Run all)
    if not feito:
        try:
            page.locator("body").click(position={"x": 30, "y": 300})
            page.keyboard.press("Control+F9")
            feito = True
        except Exception as e:
            log("falha no atalho: " + str(e)[:80])
    page.wait_for_timeout(6000)
    fechar_dialogos(page)
    log("Run all enviado" if feito else "NAO consegui clicar em Run all")


def abrir_e_rodar(page):
    log("abrindo notebook: " + NOTEBOOK)
    try:
        page.goto(NOTEBOOK, wait_until="domcontentloaded", timeout=120000)
    except Exception as e:
        log("erro ao abrir: " + str(e)[:120])
        return False
    page.wait_for_timeout(8000)
    if "accounts.google.com" in page.url:
        log("LOGIN_GOOGLE_EXPIRADO — a sessao do secret GOOGLE_STATE nao vale mais. Gere de novo.")
        return False
    log("pagina carregada: " + page.url[:100])
    run_all(page)
    return True


def main():
    ini = time.time()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled", "--no-first-run",
                  "--no-default-browser-check", "--disable-dev-shm-usage", "--window-size=1366,900"],
        )
        ctx = pagar_estado(browser)
        page = ctx.new_page()
        page.set_default_timeout(60000)
        # já está no ar? nao precisa clicar em nada
        url, ok = estado_atual()
        if ok:
            log("DEX ja esta online em " + url)
        else:
            if not abrir_e_rodar(page):
                browser.close()
                sys.exit(2)

        online_desde = None
        falhas = 0
        ultimo_run = time.time()
        while time.time() - ini < DURACAO_MAX:
            time.sleep(30)
            url, ok = estado_atual()
            if ok:
                if online_desde is None:
                    online_desde = time.time()
                    log("DEX ONLINE em " + url)
                falhas = 0
                continue
            if online_desde is None:
                # ainda subindo: espera ate ESPERA_INICIAL, depois tenta de novo
                if time.time() - max(ultimo_run, ini) > ESPERA_INICIAL:
                    log("nao subiu a tempo; abrindo o notebook de novo")
                    ultimo_run = time.time()
                    try:
                        page.close()
                    except Exception:
                        pass
                    page = ctx.new_page()
                    abrir_e_rodar(page)
                continue
            falhas += 1
            log(f"hub fora do ar ({falhas}/3)")
            if falhas >= 3:
                log("DEX caiu; reabrindo o notebook e rodando de novo")
                online_desde = None
                falhas = 0
                ultimo_run = time.time()
                try:
                    page.close()
                except Exception:
                    pass
                page = ctx.new_page()
                abrir_e_rodar(page)
        log("tempo do job acabou; saindo")
        browser.close()


if __name__ == "__main__":
    main()
