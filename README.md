# dex-colab

Robô que liga o DEX no Google Colab com um clique no site https://dex-pietr.netlify.app.

- `colab_robot.py`: abre o notebook no Colab (com a sessão Google do secret `GOOGLE_STATE`) e clica em Runtime > Run all. Monitora o hub até o DEX subir e reabre se cair.
- `.github/workflows/ligar.yml`: workflow disparado pelo botão do site via `POST https://dex-pietr.netlify.app/api/ligar`.
- `DEX_Colab.ipynb`: notebook usado pelo robô. Ele lê o `DEX.zip` do Meu Drive da conta (o `.env` fica só no Drive, nunca aqui).

## Secrets

- `GOOGLE_STATE` (obrigatório): sessão Google em formato `storage_state` do Playwright (cookies dos domínios google.com/googleusercontent.com). Renove quando o Google expirar (o robô avisa no log com `LOGIN_GOOGLE_EXPIRADO`).

## Variável opcional

- `NOTEBOOK_URL`: link do notebook. Padrão: este repositório no GitHub.
