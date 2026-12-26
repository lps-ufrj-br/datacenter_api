# Proposta de Evolução — `play` CLI (`datacenter`)

**Gestão Unificada de Identidade (LDAP + Kerberos), OpenVPN, Notificações por E-mail (`cluster@lps.ufrj.br`) e Sincronização de Ferramentas (`make setup-tools`)**

- **Escopo:** Repositórios `datacenter`, `authenticator` e `openvpn` (com integração de deploy de ferramentas para todos os repositórios LPS/UFRJ)
- **Stack:** Python 3.9+, Typer, Rich, Pydantic, `ldap3`, Ansible (`ansible-runner`), Jinja2, `smtplib` (stdlib)
- **Status:** Proposta Técnica para Revisão

---

## 1. Visão Geral e Arquitetura

Hoje o `datacenter` (`play` CLI) já gerencia clusters Proxmox (`play cluster`), VMs (`play vm`) e SLURM (`play slurm`), enquanto os servidores de infraestrutura já possuem assistentes CLI próprios instalados em `/usr/local/sbin` ou `/usr/local/bin` via `make setup-tools` (`auth-user`, `auth-backup`, `vpn-user`, `vpn-backup`, `setnode`, `set2fa`, etc.).

A proposta transforma o `play` no **painel de controle unificado (Thin Control Plane)** do laboratório: em vez de duplicar lógica de LDAP, Kerberos ou EasyRSA dentro do `datacenter`, o `play` orquestra remotamente os CLIs oficiais de cada servidor via **Ansible/SSH**, trocando **JSON estruturado e validado com Pydantic**.

```mermaid
flowchart TD
    Admin["Admin (Estação Local)<br/>play CLI (datacenter)"]

    subgraph ControlPlane["datacenter (Thin Control Plane)"]
        UserOrch["play user<br/>Onboarding / Offboarding / Audit"]
        AuthCmd["play auth<br/>LDAP + Kerberos"]
        VpnCmd["play vpn<br/>OpenVPN + sync-ldap"]
        ToolsCmd["play tools<br/>git pull + make setup-tools"]
        NotifyCmd["play notify / --send-email<br/>SMTP cluster@lps.ufrj.br"]
    end

    Admin --> ControlPlane

    AuthCmd -->|"Ansible + JSON"| AuthSrv["auth-server (146.164.147.3)<br/>auth-user v2 (LDAP + Kerberos)<br/>auth-backup"]
    VpnCmd -->|"Ansible + JSON + fetch .ovpn"| VpnSrv["vpn-server (146.164.147.6)<br/>vpn-user (EasyRSA + sync-ldap)<br/>vpn-backup"]
    UserOrch --> AuthCmd
    UserOrch --> VpnCmd
    UserOrch --> NotifyCmd
    UserOrch -.->|"Opcional: 2FA / Home"| LoginSrv["login-server (146.164.147.41)<br/>set2fa / /mnt/market_place"]

    ToolsCmd -->|"Ansible sync_tools.yaml"| AllHosts["Todos os Servidores<br/>auth / vpn / slurmctld / login / dns / vm"]
    NotifyCmd -->|"SMTP TLS (587)"| MailSrv["Google Workspace / SMTP<br/>cluster@lps.ufrj.br"]
```

### Princípios Arquiteturais
1. **Fonte única de lógica:** os CLIs nos servidores (`auth-user`, `vpn-user`) continuam funcionando localmente de forma independente e passam a servir de backend JSON para o `play`.
2. **Tipagem estrita e validação:** todos os contratos de entrada/saída usam modelos **Pydantic** (`typing` completo) e saídas legíveis com tabelas **Rich** + opção `--json`.
3. **Sem senhas hardcoded:** uso de `CLUSTER_MASTER_KEY` em memória/env, acesso LDAP local no `auth-server` via socket Unix `ldapi:///` (`EXTERNAL` SASL auth como `root`, sem senha de admin em disco) e arquivos sensíveis sempre salvos com `chmod 0600`.
4. **Idempotência e segurança operacional:** flags `--dry-run`, confirmação explícita para operações destrutivas ou em lote, e modo seguro de offboarding (`lock` + revogação de VPN por padrão).

---

## 2. Módulo 1 — Pré-requisito no `authenticator`: `auth-user` v2 (LDAP + Kerberos)

### Gap Atual
Atualmente, `authenticator/files/tools/auth-user` gerencia apenas **Kerberos** (`kadmin.local`), enquanto a criação e atualização de usuários no **OpenLDAP** ainda dependem da interface web do LAM (`http://auth-server.lps.ufrj.br/lam/`).

### Evolução Proposta
Reescrever/expandir `authenticator/files/tools/auth-user` usando **Typer + Rich + Pydantic + `ldap3`** (com conexão local `ldapi:///` autenticada via `SASL EXTERNAL`, já autorizada pelo `olcAccess` em `config.ldif` para `uid=0/gid=0`), unificando **OpenLDAP + Kerberos** em um único utilitário:

| Comando | Descrição |
| :--- | :--- |
| `auth-user list [--json] [--only-inconsistent]` | Lista todos os usuários cruzando `ou=People,dc=lps,dc=ufrj,dc=br` (LDAP) com `kadmin.local list_principals` (Kerberos), sinalizando contas presentes em apenas um dos serviços ou bloqueadas. |
| `auth-user create <uid> --first-name ... --last-name ... [--mail ...] [--group lps] [--shell /bin/bash] [--password ... \| --random-password] [--need-change/--no-need-change] [--json]` | Valida padrão `nome.sobrenome` (minúsculas), calcula automaticamente o próximo `uidNumber` livre (`max(uidNumber) + 1`, começando em `10000`), cria entrada `posixAccount` + `inetOrgPerson` no OpenLDAP, adiciona aos grupos extras (se informados) e cria o principal no Kerberos (`+needchange`). |
| `auth-user update <uid> [--first-name ...] [--last-name ...] [--mail ...] [--shell ...] [--add-group ...] [--remove-group ...] [--json]` | Atualiza atributos no OpenLDAP (`cn`, `givenName`, `sn`, `mail`, `loginShell`) e associação de grupos (`memberUid` em `ou=group`). |
| `auth-user reset-password <uid> [--password ... \| --random-password] [--need-change/--no-need-change] [--json]` | Altera a senha no Kerberos (com gerador seguro `secrets` quando `--random-password`) e força troca no próximo login. |
| `auth-user lock <uid> [--json]` | Desabilita emissão de tickets Kerberos (`modify_principal -allow_tix <uid>`), bloqueando acesso imediatamente sem destruir o `uidNumber` nem o `/home/<uid>`. |
| `auth-user unlock <uid> [--json]` | Reabilita login no Kerberos (`modify_principal +allow_tix <uid>`). |
| `auth-user delete <uid> [--keep-ldap \| --keep-krb] [--force] [--json]` | Remove a conta do Kerberos e/ou OpenLDAP (também remove o `uid` de `memberUid` dos grupos POSIX). |
| `auth-user groups [--json]` | Lista todos os grupos POSIX em `ou=group,dc=lps,dc=ufrj,dc=br`, `gidNumber` e membros. |

#### Modelos Pydantic em `auth-user`
- `AuthUserRecord`: `uid`, `cn`, `given_name`, `sn`, `mail`, `uid_number`, `gid_number`, `home_directory`, `login_shell`, `groups`, `in_ldap`, `in_kerberos`, `kerberos_locked`
- `AuthCreateResult`: `uid`, `uid_number`, `gid_number`, `cn`, `mail`, `temporary_password`, `need_change`, `ldap_created`, `kerberos_created`
- `AuthUserListDump`: `generated_at`, `ldap_base_dn`, `kerberos_realm`, `total`, `inconsistent_count`, `users`

#### Atualizações no `authenticator`
- `scripts/06_setup_tools.sh` e `Makefile`: garantir instalação de `typer`, `rich`, `pydantic` e `ldap3` via `pip3` no `make setup-tools`.

---

## 3. Módulo 2 — Gestão Unificada de Usuários (`play user`)

O comando `play user` coordena **auth-server + vpn-server** (e opcionalmente **login-server** e **e-mail**) em fluxos atômicos de ponta a ponta.

### 3.1 `play user list` (Visão 360°)
Consulta `auth-user list --json` no `auth-server` e `vpn-user list --json` no `vpn-server` em paralelo e consolida em uma única tabela Rich:

```text
╭──────────────────┬──────────────────────────────┬───────┬──────┬──────────┬─────────┬─────────────────────────╮
│ Username         │ Full Name                    │ UID   │ LDAP │ Kerberos │ OpenVPN │ Email                   │
├──────────────────┼──────────────────────────────┼───────┼──────┼──────────┼─────────┼─────────────────────────┤
│ joao.pinto       │ Joao Victor Da Fonseca Pinto │ 10000 │ OK   │ ACTIVE   │ VALID   │ joao.pinto@lps.ufrj.br  │
│ maria.silva      │ Maria Silva                  │ 10042 │ OK   │ ACTIVE   │ VALID   │ maria.silva@lps.ufrj.br │
│ ex.aluno         │ Ex Aluno                     │ 10018 │ OK   │ LOCKED   │ REVOKED │ ex.aluno@lps.ufrj.br    │
╰──────────────────┴──────────────────────────────┴───────┴──────┴──────────┴─────────┴─────────────────────────╯
```

Filtros suportados: `--only-active`, `--only-locked`, `--without-vpn`, `--json`, `-o report.json`.

### 3.2 `play user create` (Onboarding Completo em 1 Comando)

```mermaid
sequenceDiagram
    actor Admin
    participant Play as play user create
    participant Auth as auth-server (auth-user)
    participant VPN as vpn-server (vpn-user)
    participant Mail as SMTP (cluster@lps.ufrj.br)

    Admin->>Play: play user create maria.silva --first-name Maria --last-name Silva --mail maria@lps.ufrj.br --with-vpn --send-email
    Play->>Auth: sudo auth-user create maria.silva ... --random-password --json
    Auth-->>Play: JSON (uidNumber, krb_temp_password)
    Play->>VPN: sudo vpn-user create maria.silva --password <random> --json
    VPN-->>Play: JSON (ovpn_remote_path)
    Play->>VPN: Fetch maria.silva.ovpn (local chmod 0600)
    Play->>Play: Salva credentials.json/csv (chmod 0600) e exibe tabela Rich
    opt --send-email
        Play->>Mail: Envia e-mail de boas-vindas + anexo maria.silva.ovpn
        Mail-->>Play: 250 OK
    end
    Play-->>Admin: Resumo completo + status do e-mail
```

**Opções principais:**
- `USERNAME` (argumento): padrão `nome.sobrenome` (validado antes de qualquer chamada remota).
- `--first-name`, `--last-name` (obrigatórios para LDAP).
- `--mail`: e-mail do usuário (gravado no LDAP e usado como destinatário quando `--send-email` está ativo).
- `--group`: grupo primário/adicional (padrão `lps`).
- `--krb-password`: senha inicial Kerberos (se omitida, gera senha aleatória forte automaticamente e marca `+needchange`).
- `--with-vpn / --no-vpn`: cria certificado OpenVPN junto (padrão `--with-vpn`).
- `--vpn-password` / `--vpn-nopass`: senha da chave privada `.ovpn` (se omitida e sem `--vpn-nopass`, gera senha aleatória segura de 16 caracteres).
- `--ca-password`: passphrase da CA OpenVPN (ou variável `OPENVPN_CA_PASS` / prompt oculto).
- `-d / --output-dir`: pasta local para salvar `<uid>.ovpn`, `credentials.csv` e `credentials.json` (`chmod 0700`/`0600`).
- `--send-email`: envia e-mail automático via `cluster@lps.ufrj.br` (detalhado na Seção 5).
- `--split-email`: envia em 2 e-mails separados (anexo `.ovpn` em um, senhas em outro).
- `--dry-run`: simula todo o plano de criação sem alterar os servidores nem enviar e-mail.

### 3.3 `play user update`
Atualiza dados do usuário no OpenLDAP (`--first-name`, `--last-name`, `--mail`, `--shell`, `--add-group`, `--remove-group`).

### 3.4 `play user reset-password`
Reseta a senha Kerberos (`--random` ou `--password`) com `+needchange`. Aceita `--send-email` para notificar o usuário automaticamente com a nova senha temporária.

### 3.5 `play user revoke` (Offboarding Completo em 1 Comando)
Desliga o acesso do usuário com segurança:
- **Comportamento padrão (seguro):**
  1. Bloqueia login no Kerberos (`auth-user lock <uid>`), preservando `uidNumber` e `/home/<uid>` para rastreabilidade/auditoria.
  2. Revoga e remove os arquivos do certificado OpenVPN (`vpn-user revoke <uid> --remove --force`).
  3. (Opcional `--clear-2fa`) Remove o arquivo TOTP do usuário em `/mnt/market_place/security/2fa` no `login-server`.
- **Modo destrutivo (`--delete`):** além de revogar a VPN, remove permanentemente o principal do Kerberos e a entrada do LDAP (exige confirmação interativa ou `--force`).

### 3.6 `play user audit` (Auditoria de Consistência)
Cruza LDAP, Kerberos e OpenVPN e gera relatório (tabela Rich + `--json`) destacando anomalias:
- Usuários com certificado OpenVPN `VALID` que **não existem no LDAP** ou estão **LOCKED no Kerberos** (risco de segurança!).
- Usuários presentes no **LDAP** sem principal no **Kerberos** (não conseguem logar).
- Principals de usuário no **Kerberos** sem entrada no **LDAP** (UID órfão).
- Usuários ativos no LDAP que ainda **não possuem VPN**.

---

## 4. Módulo 3 — Comandos Diretos por Serviço (`play auth` e `play vpn`)

Além do orquestrador `play user`, expor wrappers diretos para administração fina de cada servidor:

### 4.1 `play auth ...` (Wrapper de `auth-server`)
- `play auth list [--json]`
- `play auth create / update / delete / lock / unlock / reset-password`
- `play auth groups`
- `play auth backup` (executa `sudo auth-backup dump` no `auth-server`)

### 4.2 `play vpn ...` (Wrapper de `vpn-server`)
- `play vpn list [--status VALID|REVOKED|EXPIRED] [--json]`
- `play vpn create <uid> [--password ... | --random-pass | --nopass] [-d ./out] [--send-email --to ...]`
- `play vpn get <uid> [-o ./<uid>.ovpn]` (exporta no servidor e baixa direto para sua estação local com `chmod 0600`)
- `play vpn revoke <uid> [--remove] [--force]`
- `play vpn sync-ldap [--dry-run] [--group lps] [--exclude ...] [--recreate-revoked] [-d ./ovpn-sync] [--send-email]`
  - Executa `vpn-user sync-ldap` no `vpn-server`, transfere os `.ovpn` + `credentials.csv`/`json` para sua máquina local (limpando a cópia temporária remota após o download!) e opcionalmente envia os e-mails individuais usando o campo `mail` do LDAP.
- `play vpn backup` / `play vpn status` / `play vpn restart`

---

## 5. Módulo 4 — Envio Automático de E-mail (`--send-email` via `cluster@lps.ufrj.br`)

Sim — **é 100% possível** enviar automaticamente um e-mail a partir de `cluster@lps.ufrj.br` contendo o arquivo `.ovpn`, as senhas iniciais e instruções de primeiro acesso, usando apenas a biblioteca padrão do Python (`smtplib` + `email.message.EmailMessage`) e templates **Jinja2** (já presente no `datacenter`).

### 5.1 Configuração SMTP (`config.env` / `.env`)
Como o domínio `lps.ufrj.br` utiliza **Google Workspace**, basta gerar uma **App Password (Senha de App)** para a conta `cluster@lps.ufrj.br` (com 2FA ativado na conta Google) — ou apontar para um SMTP relay interno caso exista:

```bash
# ==============================================================================
# Email Notification Configuration (SMTP - cluster@lps.ufrj.br)
# ==============================================================================
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USE_TLS=true
SMTP_USER=cluster@lps.ufrj.br
SMTP_PASSWORD=               # App Password do Google Workspace (nunca commitar!)
SMTP_FROM_NAME="LPS / UFRJ Cluster Administration"
SMTP_REPLY_TO=cluster@lps.ufrj.br
SMTP_DEFAULT_CC=cluster@lps.ufrj.br
```

> Se `SMTP_PASSWORD` não estiver no ambiente quando `--send-email` for usado, o `play` solicita de forma oculta no terminal (mesmo padrão já usado para `CLUSTER_MASTER_KEY`).

### 5.2 Modos de Envio e Segurança

| Flag / Comando | Comportamento |
| :--- | :--- |
| `--send-email` | Envia e-mail de boas-vindas (HTML + texto puro) para `--mail` (ou `--to`), anexando `<uid>.ovpn` e incluindo a senha temporária do cluster + senha da chave VPN. |
| `--split-email` | *(Recomendado para maior segurança)* Envia **2 e-mails separados**: (1) Boas-vindas, instruções e anexo `<uid>.ovpn`; (2) Credenciais (senha temporária do cluster e senha da chave VPN) com assunto distinto. |
| `--email-preview` | Não conecta ao SMTP — renderiza o e-mail em `<output-dir>/<uid>_welcome.html` (e `.eml`) para conferência visual antes de disparar. |
| `--cc <email>` | Sobrescreve/adiciona cópia (padrão `SMTP_DEFAULT_CC`, ex: `cluster@lps.ufrj.br`, para registro da equipe de infra). |
| `play notify test --to seu@lps.ufrj.br` | Testa autenticação SMTP e entrega de e-mail da conta `cluster@lps.ufrj.br` antes de usar em produção. |

### 5.3 Conteúdo do E-mail de Onboarding (Template Jinja2)
Templates versionados em `datacenter/data/templates/emails/`:
- `onboarding.html.j2` / `onboarding.txt.j2`:
  - Saudação com o nome completo (`cn`) e username (`uid`).
  - **Credenciais do Cluster (SSH/SLURM):** servidor `login-server.lps.ufrj.br`, usuário `<uid>`, senha temporária (com aviso de troca obrigatória no 1º acesso via `kpasswd`).
  - **Acesso VPN (OpenVPN):** instruções de importação do arquivo `<uid>.ovpn` em anexo + senha da chave privada (ou aviso de que a senha foi enviada em e-mail separado quando `--split-email`).
  - **Primeiros passos:** links para documentação do LPS (OpenVPN, SSH, `set2fa`, SLURM `sbatch`).
- `vpn_only.html.j2`: usado por `play vpn create --send-email` e `play vpn sync-ldap --send-email`.
- `password_reset.html.j2`: usado por `play user reset-password --send-email`.

> **Proteção contra envio acidental em lote:** no `play vpn sync-ldap --send-email`, o CLI exibe a lista completa de destinatários e exige confirmação interativa (`Send N emails from cluster@lps.ufrj.br? [y/N]`) antes de disparar, pulando usuários que não tenham atributo `mail` preenchido no LDAP (com aviso claro na tabela final).

### 5.4 Modelo do E-mail de Boas-Vindas (com Anexo `.ovpn`, Senhas e Tutorial macOS / Windows / Linux)

Abaixo está o modelo completo que será renderizado (em versão **HTML** e **texto puro** como fallback) pelo template `data/templates/emails/onboarding.html.j2`:

```markdown
De: LPS / UFRJ Cluster Administration <cluster@lps.ufrj.br>
Para: {{ full_name }} <{{ mail }}>
Cc: cluster@lps.ufrj.br
Assunto: [LPS/UFRJ] Bem-vindo(a) ao Cluster Caloba — Suas Credenciais e Acesso VPN
Anexo: {{ username }}.ovpn

--------------------------------------------------------------------------------

Olá, {{ full_name }}!

Seja bem-vindo(a) à infraestrutura computacional do Laboratório de Processamento
de Sinais (LPS / UFRJ). Sua conta no cluster Caloba e seu perfil de acesso remoto
via OpenVPN foram criados com sucesso.

================================================================================
1. SUAS CREDENCIAIS DE ACESSO
================================================================================

  • Usuário (Cluster / SSH) : {{ username }}
  • Servidor de Acesso      : login-server.lps.ufrj.br
  • Senha Temporária (SSH)  : {{ krb_temp_password }}
    (Troca obrigatória no primeiro acesso via comando `kpasswd`)

  • Arquivo VPN (em anexo)  : {{ username }}.ovpn
  • Senha da Chave VPN      : {{ vpn_password }}
    (Se o modo --split-email estiver ativo, esta linha informa que as senhas
     seguem em um segundo e-mail separado)

Guarde suas credenciais em local seguro e não compartilhe seu arquivo `.ovpn`
com terceiros.

================================================================================
2. COMO CONFIGURAR A VPN (OpenVPN)
================================================================================

Para acessar os servidores do laboratório fora da rede interna do LPS, conecte-se
primeiro à VPN utilizando o arquivo `{{ username }}.ovpn` anexado a este e-mail.

--- macOS (Recomendado: Tunnelblick) ---
  1. Baixe e instale o Tunnelblick (gratuito e open-source):
     https://tunnelblick.net/downloads.html
     (Alternativa oficial: OpenVPN Connect — https://openvpn.net/client/)
  2. Salve o anexo `{{ username }}.ovpn` no seu Mac.
  3. Dê um clique duplo no arquivo `{{ username }}.ovpn` (ou arraste-o para o
     ícone do Tunnelblick na barra superior do macOS) e clique em "Instalar"
     ("Somente para mim").
  4. Clique no ícone do Tunnelblick na barra de menus -> "Conectar {{ username }}".
  5. Quando solicitado, informe a **Senha da Chave VPN** acima (você pode marcar
     para salvar nas Chaves do macOS / Keychain).

--- Windows (Recomendado: OpenVPN GUI ou OpenVPN Connect) ---
  Opção A — OpenVPN GUI (Community):
  1. Baixe e instale o OpenVPN Community Client:
     https://openvpn.net/community-downloads/
  2. Abra o OpenVPN GUI (ícone na bandeja do sistema, perto do relógio).
  3. Clique com o botão direito no ícone -> "Importar" -> "Importar arquivo..."
     e selecione `{{ username }}.ovpn`.
  4. Clique novamente com o botão direito -> "Conectar".
  5. Digite a **Senha da Chave VPN** quando solicitada.

  Opção B — OpenVPN Connect:
  1. Baixe em: https://openvpn.net/client/
  2. Vá em "Upload File" -> "Browse", selecione `{{ username }}.ovpn` e clique
     em "Connect", informando a **Senha da Chave VPN**.

--- Linux (Ubuntu / Debian / Fedora) ---
  Opção A — Interface Gráfica (GNOME / NetworkManager):
  1. Instale o plugin OpenVPN do NetworkManager (Ubuntu/Debian):
     sudo apt update && sudo apt install -y openvpn network-manager-openvpn-gnome
  2. Abra Configurações -> Rede -> VPN (+) -> "Importar de arquivo...".
  3. Selecione `{{ username }}.ovpn`, informe a **Senha da Chave VPN** no campo
     de senha da chave privada e salve.
  4. Ative a conexão VPN pelo menu de rede.

  Opção B — Terminal (CLI):
  1. Instale o cliente OpenVPN:
     - Debian/Ubuntu : sudo apt update && sudo apt install -y openvpn
     - Fedora/RHEL   : sudo dnf install -y openvpn
  2. Conecte-se apontando para o arquivo baixado:
     sudo openvpn --config {{ username }}.ovpn
  3. Informe a **Senha da Chave VPN** quando solicitado no terminal e mantenha
     a aba aberta enquanto estiver usando a VPN.

================================================================================
3. PRIMEIRO ACESSO AO CLUSTER (SSH)
================================================================================

Com a VPN conectada, abra um terminal (macOS/Linux ou PowerShell no Windows) e
conecte-se ao servidor de login:

  ssh {{ username }}@login-server.lps.ufrj.br

No primeiro login:
  1. Informe sua **Senha Temporária (SSH)** listada na Seção 1.
  2. O sistema solicitará imediatamente a criação da sua nova senha pessoal
     (ou execute `kpasswd` após logar).
  3. (Se o 2FA estiver ativo no login-server) Siga as instruções na tela ou
     execute `set2fa` para vincular o Google Authenticator / app TOTP.

================================================================================
4. DOCUMENTAÇÃO E SUPORTE
================================================================================

  • Portal de Infraestrutura LPS : https://sites.google.com/lps.ufrj.br/infra/início
  • Suporte / Dúvidas            : cluster@lps.ufrj.br

Bom trabalho no cluster!
Equipe de Infraestrutura — LPS / UFRJ
```

---

## 6. Módulo 5 — Sincronização de Repositórios e Ferramentas (`play tools`)

Sempre que uma ferramenta CLI ou script auxiliar for atualizado em qualquer repositório (`worknode`, `slurmcontrol`, `openvpn`, `authenticator`, `bastion`, `domain`, `hostnode`), o `play tools` atualiza os clones remotos via Git e executa `sudo make setup-tools` automaticamente em todos os servidores correspondentes.

### 6.1 Catálogo Declarativo (`datacenter/data/tools_repos.yaml`)
Validado via Pydantic, com suporte a **detecção automática de diretório** (`search_paths`) porque servidores diferentes podem ter o repositório em `/root/<repo>`, `/home/cluster/<repo>` ou `/cluster/<repo>`:

```yaml
components:
  authenticator:
    hosts: auth
    repo_url: https://github.com/lps-ufrj-br/authenticator.git
    branch: main
    search_paths:
      - /cluster/authenticator
      - /home/cluster/authenticator
      - /root/authenticator
    default_path: /root/authenticator
    make_target: setup-tools

  openvpn:
    hosts: vpn
    repo_url: https://github.com/lps-ufrj-br/openvpn.git
    branch: main
    search_paths:
      - /cluster/openvpn
      - /home/cluster/openvpn
      - /root/openvpn
    default_path: /root/openvpn
    make_target: setup-tools

  slurmcontrol:
    hosts: slurmctld
    repo_url: https://github.com/lps-ufrj-br/slurmcontrol.git
    branch: main
    search_paths:
      - /cluster/slurmcontrol
      - /home/cluster/slurmcontrol
      - /root/slurmcontrol
    default_path: /root/slurmcontrol
    make_target: setup-tools

  bastion:
    hosts: login
    repo_url: https://github.com/lps-ufrj-br/bastion.git
    branch: main
    search_paths:
      - /cluster/bastion
      - /home/cluster/bastion
      - /root/bastion
    default_path: /root/bastion
    make_target: setup-tools

  domain:
    hosts: dns
    repo_url: https://github.com/lps-ufrj-br/domain.git
    branch: main
    search_paths:
      - /cluster/domain
      - /home/cluster/domain
      - /root/domain
    default_path: /root/domain
    make_target: setup-tools

  worknode:
    hosts: vm
    repo_url: https://github.com/lps-ufrj-br/worknode.git
    branch: main
    search_paths:
      - /root/worknode
      - /home/cluster/worknode
      - /cluster/worknode
    default_path: /root/worknode
    make_target: setup-tools
```

### 6.2 Comandos CLI (`play tools ...`)

| Comando | Descrição |
| :--- | :--- |
| `play tools list` | Exibe os componentes cadastrados em `data/tools_repos.yaml`, grupos alvo, URLs e caminhos de busca. |
| `play tools status [COMPONENT]` | Consulta remotamente (somente leitura) o caminho encontrado, branch, commit local vs `origin/<branch>` e se o working tree está limpo ou sujo (`dirty`). |
| `play tools sync <COMPONENT>` | Atualiza o repositório (`git fetch && git pull --ff-only`) e roda `sudo make setup-tools` nos hosts do componente. |
| `play tools sync --all` | Atualiza **todos** os componentes cadastrados em sequência e imprime tabela consolidada. |

**Flags do `play tools sync`:**
- `--hosts caloba10,caloba11`: restringe o sync a hosts específicos (ideal para validar em 1 nó antes de aplicar no cluster inteiro).
- `--path /root/worknode`: força um caminho específico no host remoto.
- `--branch <branch>`: sobrescreve a branch padrão do catálogo.
- `--clone-if-missing / --no-clone-if-missing`: clona automaticamente em `default_path` caso o repo não exista em nenhum `search_paths` (padrão: ativo).
- `--reset`: força `git reset --hard origin/<branch>` caso existam modificações locais bloqueando o `git pull --ff-only` (por padrão, **não descarta** alterações locais e reporta `DIRTY_SKIPPED` com aviso claro).
- `--only-if-changed`: só executa `make setup-tools` se o hash do commit mudou (padrão: `false`, sempre re-executa `make setup-tools` para garantir binários/dependências sincronizados).
- `--dry-run`: simula o sync sem modificar arquivos nem rodar `make`.

### 6.3 Fluxo no Playbook `data/playbooks/sync_tools.yaml`
Para cada host alvo:
1. Procura o primeiro diretório existente em `search_paths` (ou usa `--path`).
2. Se não encontrado e `--clone-if-missing` estiver ativo: executa `git clone -b <branch> <repo_url> <default_path>`.
3. Captura `commit_before` e verifica `git status --porcelain`.
4. Executa `git fetch origin <branch>`:
   - Se limpo: `git pull --ff-only origin <branch>`.
   - Se sujo e `--reset`: `git reset --hard origin/<branch>`.
   - Se sujo sem `--reset`: aborta apenas aquele host com status `DIRTY` sem perder alterações locais.
5. Captura `commit_after`.
6. Executa `make <make_target>` (padrão `setup-tools`) como `root`.
7. Emite JSON estruturado por host para o `play tools` montar a tabela final:

```text
╭─────────────┬───────────────┬───────────────────────┬───────────────────┬─────────────┬─────────╮
│ Host        │ Component     │ Repo Path             │ Commit            │ setup-tools │ Status  │
├─────────────┼───────────────┼───────────────────────┼───────────────────┼─────────────┼─────────┤
│ auth-server │ authenticator │ /cluster/authenticator│ a1b2c3d → f4e5d6c │ OK          │ UPDATED │
│ vpn-server  │ openvpn       │ /cluster/openvpn      │ 9c8b7a6 → 1d2e3f4 │ OK          │ UPDATED │
│ slurm-server│ slurmcontrol  │ /cluster/slurmcontrol │ 3b4c5d6 → 3b4c5d6 │ OK          │ UP2DATE │
│ caloba10    │ worknode      │ /root/worknode        │ 5e6f7a8 → 8c9d0e1 │ OK          │ UPDATED │
╰─────────────┴───────────────┴───────────────────────┴───────────────────┴─────────────┴─────────╯
```

---

## 7. Mudanças Técnicas e Estrutura de Arquivos

### 7.1 Inventário Ansible (`datacenter/data/hosts`)
Adicionar os servidores de infraestrutura faltantes:
```ini
[auth]
auth-server ansible_host=146.164.147.3 ansible_user=cluster ansible_password=$CLUSTER_MASTER_KEY

[vpn]
vpn-server ansible_host=146.164.147.6 ansible_user=cluster ansible_password=$CLUSTER_MASTER_KEY

[dns]
dns-server ansible_host=146.164.147.2 ansible_user=cluster ansible_password=$CLUSTER_MASTER_KEY
```

### 7.2 Extensão do `AnsibleClient` (`datacenter/client/ansible_client.py`)
Hoje `run_playbook()` retorna apenas `bool`. Adicionar métodos estruturados usando `ansible-runner`:
- `run_remote_command(hosts, command, become=True, env=None) -> Dict[str, RemoteCommandResult]` — captura `rc`, `stdout`, `stderr` por host (via callback de eventos do `ansible-runner`), permitindo parse direto de JSON retornado por `auth-user --json` e `vpn-user --json`.
- `fetch_file(host, remote_path, local_path, become=True, remove_remote=False) -> Path` — transfere `.ovpn` e artefatos de forma segura, aplicando `chmod 0600` no destino local e removendo arquivos temporários sensíveis do host remoto.

### 7.3 Novos Arquivos no `datacenter`
```text
datacenter/
├── PROPOSTA_PLAY.md                          # Este documento
├── config.env.example                        # + variáveis SMTP_* e OPENVPN_CA_PASS
├── data/
│   ├── hosts                                 # + grupos [auth], [vpn], [dns]
│   ├── tools_repos.yaml                      # Catálogo declarativo de repos & setup-tools
│   ├── playbooks/
│   │   ├── remote_cmd.yaml                   # Execução estruturada com env/become
│   │   ├── fetch_file.yaml                   # Download seguro de .ovpn / credenciais
│   │   └── sync_tools.yaml                   # Descoberta de repo + git pull + make setup-tools
│   └── templates/
│       └── emails/
│           ├── onboarding.html.j2            # E-mail de boas-vindas (HTML)
│           ├── onboarding.txt.j2             # E-mail de boas-vindas (texto puro)
│           ├── onboarding_credentials.txt.j2 # 2º e-mail quando --split-email
│           ├── vpn_only.html.j2              # Envio apenas de perfil VPN
│           └── password_reset.txt.j2         # Notificação de reset de senha
├── datacenter/
│   ├── identity/
│   │   ├── __init__.py
│   │   ├── models.py                         # Modelos Pydantic (Auth, VPN, User360, Audit)
│   │   └── manager.py                        # AuthManager, VpnManager, UserOrchestrator
│   ├── notify/
│   │   ├── __init__.py
│   │   └── mailer.py                         # SmtpConfig (Pydantic) + EmailNotifier (smtplib + Jinja2)
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── config.py                         # Loader/validador Pydantic de tools_repos.yaml
│   │   └── manager.py                        # ToolsSyncManager (status + sync)
│   └── parsers/
│       ├── cli.py                            # Registra user, auth, vpn, tools, notify
│       ├── user.py                           # play user ...
│       ├── auth.py                           # play auth ...
│       ├── vpn.py                            # play vpn ...
│       ├── tools.py                          # play tools ...
│       └── notify.py                         # play notify ...
└── tests/
    ├── test_identity_manager.py              # Testes unitários de onboarding/offboarding/audit
    ├── test_tools_sync.py                    # Testes unitários de tools_repos.yaml e sync
    └── test_mailer.py                        # Testes de renderização de templates e mock SMTP
```

---

## 8. Segurança e Boas Práticas

1. **Arquivos locais de credenciais:** diretórios de saída criados com `chmod 0700`; arquivos `.ovpn`, `credentials.csv` e `credentials.json` criados com `chmod 0600`.
2. **Limpeza remota:** ao baixar `.ovpn` ou credenciais temporárias geradas no `vpn-server` durante `play user create` ou `play vpn sync-ldap`, o arquivo temporário no servidor remoto é removido automaticamente após confirmação do download local.
3. **Senhas fora do histórico e logs:** senhas (`SMTP_PASSWORD`, `OPENVPN_CA_PASS`, senhas geradas de usuários) nunca são gravadas em logs do Loguru nem passadas em argumentos visíveis no `ps` quando evitável (usando `env` / `no_log: true` nas tasks Ansible).
4. **Google Workspace App Password:** `SMTP_PASSWORD` deve ser uma App Password dedicada em `cluster@lps.ufrj.br`, revogável independentemente da senha principal da conta.
5. **Troca obrigatória no 1º login:** todas as senhas Kerberos criadas ou resetadas vêm com `+needchange`, obrigando o usuário a definir uma senha pessoal na primeira conexão.
6. **Proteção de working tree sujo no `play tools sync`:** sem `--reset`, alterações locais não commitadas em servidores nunca são sobrescritas.

---

## 9. Roadmap de Implementação

| Fase | Repositório | Entregáveis |
| :--- | :--- | :--- |
| **Fase 1** | `authenticator` | `auth-user` v2 completo (LDAP via `ldapi:///` + Kerberos, auto `uidNumber`, `--json`, Pydantic, `lock`/`unlock`/`update`/`groups`), atualização de `06_setup_tools.sh` e `Makefile`. |
| **Fase 2** | `datacenter` | Inventário `[auth]`/`[vpn]`/`[dns]`, `AnsibleClient.run_remote_command()` + `fetch_file()`, `data/tools_repos.yaml`, `sync_tools.yaml` e **`play tools list / status / sync`**. |
| **Fase 3** | `datacenter` | Módulo `datacenter/notify/` (SMTP `cluster@lps.ufrj.br`, templates Jinja2, `--split-email`, `--email-preview`) + **`play notify test`**. |
| **Fase 4** | `datacenter` | `datacenter/identity/` (`AuthManager`, `VpnManager`) + **`play auth ...`** e **`play vpn ...`** (incluindo `sync-ldap` com download local). |
| **Fase 5** | `datacenter` | `UserOrchestrator` + **`play user list / create / update / reset-password / revoke / audit`** integrando `--with-vpn` + `--send-email` + suíte completa de testes `pytest` e atualização do `README.md`. |

---

## 10. Exemplos de Uso Esperados (Pós-Implementação)

```bash
# 1. Atualizar ferramentas após git push em authenticator, openvpn ou worknode
play tools status
play tools sync authenticator
play tools sync openvpn
play tools sync worknode --hosts caloba10
play tools sync --all

# 2. Testar envio de e-mail com cluster@lps.ufrj.br
play notify test --to joao.pinto@lps.ufrj.br

# 3. Onboarding completo (LDAP + Kerberos + OpenVPN + envio de e-mail)
play user create maria.silva \
  --first-name "Maria" \
  --last-name "Silva" \
  --mail maria.silva@lps.ufrj.br \
  --with-vpn \
  --send-email \
  --split-email \
  -d ./onboarding-maria

# 4. Visão 360° e auditoria de inconsistências
play user list
play user audit

# 5. Offboarding completo (bloqueia Kerberos + revoga VPN)
play user revoke maria.silva

# 6. Gerar VPNs em lote para todos os usuários do auth-server que ainda não têm
play vpn sync-ldap --dry-run
play vpn sync-ldap -d ./ovpn-lote-2026 --send-email
```

---

## 11. Checklist de Alinhamento Antes da Implementação

- [ ] **SMTP `cluster@lps.ufrj.br`:** será utilizado via Google Workspace (`smtp.gmail.com:587` + App Password) ou servidor SMTP interno?
- [ ] **Offboarding padrão (`play user revoke`):** confirmar se mantém padrão seguro (`lock` no Kerberos + revogação VPN, e remoção definitiva apenas com `--delete`).
- [ ] **Escopo de 2FA (`login-server`):** incluir `--clear-2fa` no `play user revoke` já nesta primeira entrega?
- [ ] **Ordem de execução:** executar todas as 5 fases em sequência ou validar fase a fase?
