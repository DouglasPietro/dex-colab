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


def pedido_site():
    """Horario (ms) do ultimo pedido vindo do site (GET /api/pedido); 0 se nao ha."""
    try:
        req = urllib.request.Request(SITE + "/api/pedido",
                                     headers={"User-Agent": "dex-robo", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.load(r)
        return float(d.get("pedido_ts") or 0)
    except Exception:
        return 0.0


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


def _visivel(page, txt):
    """True se algum botao/texto com txt esta visivel (inclui shadow DOM)."""
    for sel in (f"md-filled-button:has-text('{txt}')", f"md-text-button:has-text('{txt}')",
                f"button:has-text('{txt}')", f"[role=button]:has-text('{txt}')", f"text={txt}"):
        try:
            b = page.locator(sel).first
            if b.count() and b.is_visible():
                return True
        except Exception:
            pass
    return False


def tratar_sessoes(page):
    """Fecha o aviso 'Sessoes em excesso' encerrando as outras sessoes.

    O dialogo do Colab vive em shadow DOM: body.inner_text nao enxerga, entao
    detecta pelo proprio botao 'Gerenciar sessoes' visivel.
    """
    if not _visivel(page, "Gerenciar sessões"):
        return False
    log("Sessoes em excesso: limpando...")
    clicar_texto(page, "Gerenciar sessões", 4000)
    page.wait_for_timeout(2500)
    clicar_texto(page, "Encerrar outras sessões", 4000)
    page.wait_for_timeout(2500)
    # confirmacao (se aparecer) e fechar o painel de sessoes
    for txt in ("Encerrar", "Confirmar", "Sim", "OK"):
        if _visivel(page, txt):
            clicar_texto(page, txt, 3000)
            page.wait_for_timeout(1200)
    clicar_texto(page, "Fechar", 3000)
    page.wait_for_timeout(1500)
    return True


def _enviar_run_all(page):
    """Abre o menu Ambiente de execucao e clica em Executar tudo."""
    feito = False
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
    # atalho de teclado (Ctrl+F9 = Run all) se o menu nao aparecer
    if not feito:
        try:
            page.locator("body").click(position={"x": 30, "y": 300})
            page.keyboard.press("Control+F9")
            feito = True
            log("atalho Ctrl+F9 enviado")
        except Exception as e:
            log("falha no atalho: " + str(e)[:80])
    return feito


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
    feito = _enviar_run_all(page)
    page.wait_for_timeout(3000)
    rodando = False
    for _ in range(25):
        if sem_backend(page):
            log("SEM BACK-END no Colab agora (sem maquina livre); tento de novo depois")
            clicar_texto(page, "OK")
            return
        if tratar_sessoes(page):
            # sessoes limpas: o notebook desconectou, manda rodar de novo
            fechar_dialogos(page)
            feito = _enviar_run_all(page) or feito
            page.wait_for_timeout(3000)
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


def _senha_env():
    """Senha do env.enc: env DEX_ENV_PASS ou arquivo env_pass.txt ao lado do robo."""
    s = os.environ.get("DEX_ENV_PASS", "").strip()
    if not s:
        p = Path(__file__).with_name("env_pass.txt")
        if p.exists():
            s = p.read_text(encoding="utf-8").strip()
    return s


def rodar_pelo_terminal(page):
    """Contorno do erro do Colab: sobe o DEX pelo Terminal (nao usa a celula/kernel).

    O Terminal roda na VM mesmo quando a celula trava em '0s' ou aparece
    'Nao foi possivel atribuir um back-end'. O comando baixa o boot_dex.py,
    que decifra o env.enc e inicia o servidor.
    """
    senha = _senha_env()
    if not senha:
        log("sem senha do env.enc (DEX_ENV_PASS/env_pass.txt); pulando terminal")
        return False
    fechar_dialogos(page)
    try:
        page.mouse.click(170, 881)  # aba Terminal na barra de baixo
    except Exception:
        pass
    # o painel demora a conectar no shell (VM nova leva ~20s); espera antes de digitar
    page.wait_for_timeout(20000)
    cmd = ("curl -sL https://raw.githubusercontent.com/DouglasPietro/dex-colab/main/boot_dex.py -o /content/boot.py"
           " && python3 /content/boot.py " + senha)
    try:
        page.mouse.click(920, 170)  # no prompt do Terminal (lado direito)
        page.wait_for_timeout(700)
        page.keyboard.type(cmd, delay=6)
        page.wait_for_timeout(500)
        page.keyboard.press("Enter")
        page.wait_for_timeout(900)
        page.keyboard.press("Enter")
        log("comando do Terminal enviado (boot_dex.py)")
        return True
    except Exception as e:
        log("falha ao digitar no Terminal: " + str(e)[:100])
        return False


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
    if not rodar_pelo_terminal(page):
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


def _abrir_contexto(pw, perfil, headless, args):
    if perfil:
        ctx = pw.chromium.launch_persistent_context(
            perfil, headless=headless, channel=os.environ.get("ROBO_CHANNEL", "chrome"),
            args=args, locale="pt-BR", timezone_id="America/Sao_Paulo",
            viewport={"width": 1366, "height": 900})
        return ctx, None
    browser = pw.chromium.launch(headless=False, args=args)
    return pagar_estado(browser), browser


def main():
    """Fica de guarda e liga o Colab quando o site pede (ROBO_SEMPRE=1) ou por tempo limitado.

    Modo escuta (sempre): consulta GET /api/pedido (o site grava um pedido quando o
    usuario abre o site/app e o DEX esta desligado) e liga o Colab sozinho.
    Modo normal: liga na hora e monitora por DEX_DURACAO_MIN minutos.
    """
    ini = time.time()
    perfil = os.environ.get("ROBO_PERFIL", "").strip()
    headless = os.environ.get("ROBO_HEADLESS", "").strip() == "1"
    sempre = os.environ.get("ROBO_SEMPRE", "").strip() == "1" or DURACAO_MAX <= 0
    args = ["--disable-blink-features=AutomationControlled", "--no-first-run",
            "--no-default-browser-check", "--disable-dev-shm-usage", "--window-size=1366,900"]
    log("modo: " + ("escuta do site (sempre)" if sempre else ("temporario (%d min)" % (DURACAO_MAX // 60))))
    with sync_playwright() as pw:
        ctx = browser = page = None
        estado = {"page": None, "ctx": None, "browser": None}

        def abrir_navegador():
            log("abrindo o Chrome do robo" + ((" (perfil: " + perfil + ")") if perfil else ""))
            c, b = _abrir_contexto(pw, perfil, headless, args)
            p = c.pages[0] if c.pages else c.new_page()
            p.set_default_timeout(60000)
            estado["ctx"], estado["browser"], estado["page"] = c, b, p
            return p

        def navegador_vivo():
            p = estado["page"]
            try:
                if p is not None and not p.is_closed():
                    _ = estado["ctx"].pages  # se o Chrome fechou, isso estoura
                    return True
            except Exception:
                pass
            return False

        def garantir_navegador():
            if navegador_vivo():
                return estado["page"]
            log("o Chrome do robo foi fechado; reabrindo")
            for velho in (estado["page"], estado["ctx"]):
                try:
                    if velho is not None:
                        velho.close()
                except Exception:
                    pass
            try:
                if estado["browser"] is not None:
                    estado["browser"].close()
            except Exception:
                pass
            return abrir_navegador()

        page = abrir_navegador()
        url, ok = estado_atual()
        if ok:
            log("DEX ja esta online em " + url)

        online_desde = time.time() if ok else None
        falhas = 0
        ultimo_run = ini
        ultimo_pedido = 0.0
        poll = 5 if sempre else 30
        # no modo escuta o site reenvia o pedido a cada ~45s enquanto espera; so
        # tenta de novo (nova tentativa) depois de 4 min sem o DEX subir
        intervalo_retry = 240 if sempre else ESPERA_INICIAL
        if sempre:
            # o primeiro pedido do site e atendido na hora; so o retry tem espera
            ultimo_run = ini - intervalo_retry

        def tentar_ligar(motivo):
            nonlocal ultimo_run
            ultimo_run = time.time()
            log(motivo)
            try:
                p = garantir_navegador()
                abrir_e_rodar(p)
            except Exception as exc:  # noqa: BLE001
                log("falha ao abrir o Colab: " + repr(exc)[:140])

        if not ok and not sempre:
            tentar_ligar("DEX desligado no inicio; abrindo o notebook")

        while sempre or (time.time() - ini < DURACAO_MAX):
            try:
                url, ok = estado_atual()
                if ok:
                    if online_desde is None:
                        online_desde = time.time()
                        log("DEX ONLINE em " + url)
                    falhas = 0
                elif online_desde is not None:
                    falhas += 1
                    log(f"hub fora do ar ({falhas}/3)")
                    if falhas >= 3:
                        online_desde = None
                        falhas = 0
                        log("DEX caiu (tunel/link fora do ar)")
                        if not sempre:
                            tentar_ligar("reabrindo o notebook e rodando de novo")
                elif sempre:
                    ts = pedido_site()
                    idade = (time.time() * 1000 - ts) / 1000.0
                    if ts > ultimo_pedido and 0 <= idade <= 900:
                        if time.time() - ultimo_run > intervalo_retry:
                            ultimo_pedido = ts
                            tentar_ligar("pedido do site recebido (ha %.0fs); ligando o DEX no Colab" % idade)
                else:
                    # modo temporario: ainda subindo; tenta de novo depois de ESPERA_INICIAL
                    if time.time() - ultimo_run > ESPERA_INICIAL:
                        tentar_ligar("nao subiu a tempo; abrindo o notebook de novo")
                time.sleep(poll)
            except Exception as exc:  # noqa: BLE001
                log("erro no laco do robo: " + repr(exc)[:140])
                falhas = 0
                time.sleep(10)
        log("tempo do job acabou; saindo")
        try:
            if estado["ctx"] is not None:
                estado["ctx"].close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
