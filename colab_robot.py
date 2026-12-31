"""Robo que liga o DEX no Google Colab sozinho.

Modos:
- ROBO_PERFIL=<pasta>: usa um perfil real do Chrome (ja logado no Google).
  E o modo que funciona de forma confiavel no PC.
- senao: le a sessao do secret GOOGLE_STATE (storage_state do Playwright).
  Atencao: o Google invalida essa sessao pocos minutos depois de exportar.

Abre o notebook DEX_Colab.ipynb e clica em Ambiente de execucao > Executar tudo
(ou Runtime > Run all). Depois monitora o hub do site ate o DEX subir e mantem
a sessao viva enquanto durar.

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


def clicar_texto(page, txt, timeout=2500):
    # O Colab usa botoes web-component (<md-filled-button>), nao <button>.
    for sel in (f"md-filled-button:has-text('{txt}')", f"button:has-text('{txt}')",
                f"[role=button]:has-text('{txt}')", f"text={txt}"):
        try:
            b = page.locator(sel).first
            if b.count() and b.is_visible():
                b.click(timeout=timeout)
                return sel
        except Exception:
            pass
    return ""


def fechar_dialogos(page):
    for txt in ("Executar assim mesmo", "Executar mesmo assim", "Run anyway",
                "OK", "Entendi", "Got it", "Conectar ao Google Drive",
                "Permitir", "Permitir acesso"):
        s = clicar_texto(page, txt)
        if s:
            log("cliquei: " + txt)
            return True
    return False


def aceitar_drive(page):
    """Aceita o consentimento do Google Drive no popup (conta ja logada)."""
    try:
        ctx = page.context
        for p in list(ctx.pages):
            try:
                if "accounts.google.com" not in p.url:
                    continue
                shots = os.environ.get("ROBO_SHOTS", "").strip()
                if shots:
                    try:
                        p.screenshot(path=str(Path(shots) / f"consent_{int(time.time()) % 100000}.png"))
                    except Exception:
                        pass
                for txt in ("Permitir", "Continuar", "Allow"):
                    s = clicar_texto(p, txt, 3000)
                    if s:
                        log("consentimento Google Drive: " + txt + " | url=" + p.url[:90])
                        return True
            except Exception:
                pass
    except Exception:
        pass
    return False


def sem_backend(page):
    """Dialogo 'Nao foi possivel atribuir um back-end' (Colab sem maquina livre)."""
    for sel in ("md-dialog:has-text('back-ends disponíveis')",
                "text=Não foi possível atribuir um back-end",
                "text=No backend available"):
        try:
            b = page.locator(sel).first
            if b.count() and b.is_visible():
                return True
        except Exception:
            pass
    return False


def tratar_sessoes(page):
    """Fecha o aviso 'Sessoes em excesso' encerrando as outras sessoes."""
    try:
        corpo = page.locator("body").inner_text()
    except Exception:
        return False
    if "Sessões em excesso" not in corpo:
        return False
    log("Sessoes em excesso: limpando...")
    clicar_texto(page, "Gerenciar sessões", 4000)
    page.wait_for_timeout(2500)
    clicar_texto(page, "Encerrar outras sessões", 4000)
    page.wait_for_timeout(2500)
    clicar_texto(page, "Encerrar", 4000)
    page.wait_for_timeout(1500)
    clicar_texto(page, "OK", 2000)
    page.wait_for_timeout(1000)
    clicar_texto(page, "Fechar", 3000)
    return True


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
    # 1) menu Ambiente de execucao (PT) / Runtime (EN)
    for sel in ("#runtime-menu-button", "button:has-text('Ambiente de execução')",
                "button:has-text('Runtime')"):
        try:
            b = page.locator(sel).first
            if b.count() and b.is_visible():
                b.click(timeout=5000)
                page.wait_for_timeout(1500)
                for item in ("#run-all-menu-item", "text=Executar tudo", "text=Run all",
                             "[role=menuitem]:has-text('Executar tudo')",
                             "[role=menuitem]:has-text('Run all')"):
                    it = page.locator(item).first
                    if it.count() and it.is_visible():
                        it.click(timeout=5000)
                        feito = True
                        log("clicou no menu: " + item)
                        break
                if feito:
                    break
                page.keyboard.press("Escape")
        except Exception as e:
            log("menu falhou: " + str(e)[:80])
    # 2) atalho de teclado (Ctrl+F9 = Run all)
    if not feito:
        try:
            page.locator("body").click(position={"x": 30, "y": 300})
            page.keyboard.press("Control+F9")
            feito = True
            log("atalho Ctrl+F9 enviado")
        except Exception as e:
            log("falha no atalho: " + str(e)[:80])
    page.wait_for_timeout(3000)
    rodando = False
    for _ in range(25):
        if sem_backend(page):
            log("SEM BACK-END no Colab agora (sem maquina livre); tento de novo depois")
            clicar_texto(page, "OK")
            return
        tratar_sessoes(page)
        fechar_dialogos(page)
        aceitar_drive(page)
        try:
            corpo = page.locator("body").inner_text()
            if any(k in corpo for k in ("Em execução", "Executando", "Running",
                                        "Cancelar execução", "Interromper")):
                rodando = True
                break
        except Exception:
            pass
        page.wait_for_timeout(2000)
    if not rodando:
        log("AVISO: clique enviado mas nao vi sinal de execucao (" + ("feito" if feito else "nada clicado") + ")")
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
    try:
        corpo = page.locator("body").inner_text()
        if "Fazer login" in corpo or "Sign in" in corpo:
            log("COLAB DESLOGADO — a sessao Google nao vale mais (Fazer login no topo).")
            return False
    except Exception:
        pass
    log("pagina carregada: " + page.url[:100])
    run_all(page)
    shots = os.environ.get("ROBO_SHOTS", "").strip()
    if shots:
        pasta = Path(shots)
        pasta.mkdir(parents=True, exist_ok=True)
        for i in range(4):
            page.wait_for_timeout(15000)
            fechar_dialogos(page)
            aceitar_drive(page)
            try:
                page.screenshot(path=str(pasta / f"robo_{i}.png"))
            except Exception:
                pass
            try:
                corpo = page.locator("body").inner_text()
                marcas = [k for k in ("Autorizar", "Authorize", "permitir", "Permitir",
                                      "Executando", "Running", "Erro", "Error", "Fazer login")
                          if k in corpo]
                if page.locator("iframe").count():
                    marcas.append(f"iframes={page.locator('iframe').count()}")
                log(f"shot {i}: {marcas}")
            except Exception as e:
                log(f"shot {i} erro: {str(e)[:80]}")
        log("screenshots em " + shots)
    return True


def main():
    ini = time.time()
    perfil = os.environ.get("ROBO_PERFIL", "").strip()
    headless = os.environ.get("ROBO_HEADLESS", "").strip() == "1"
    args = ["--disable-blink-features=AutomationControlled", "--no-first-run",
            "--no-default-browser-check", "--disable-dev-shm-usage", "--window-size=1366,900"]
    with sync_playwright() as pw:
        if perfil:
            log("usando perfil do Chrome: " + perfil)
            ctx = pw.chromium.launch_persistent_context(
                perfil, headless=headless, channel=os.environ.get("ROBO_CHANNEL", "chrome"),
                args=args, locale="pt-BR", timezone_id="America/Sao_Paulo",
                viewport={"width": 1366, "height": 900})
            browser = None
        else:
            browser = pw.chromium.launch(headless=False, args=args)
            ctx = pagar_estado(browser)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(60000)
        # já está no ar? nao precisa clicar em nada
        url, ok = estado_atual()
        if ok:
            log("DEX ja esta online em " + url)
        else:
            if not abrir_e_rodar(page):
                ctx.close()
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
        ctx.close()


if __name__ == "__main__":
    main()
