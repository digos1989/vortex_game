# VORTEX — Integração Nexus Mods e Reestruturação da Central de Jogo Ativo

## 1. Resumo Executivo

Esta evolução transforma a tela **Jogo Ativo** do VORTEX em uma **Central Inteligente de 7 abas** centrada em mods e trainers, integra a **API oficial do Nexus Mods (GraphQL v2 + REST v1)** de forma offline-first, introduz o **Dependency Manager** e o **Smart Mod Installer** com suporte específico para **Assassin's Creed Odyssey** (engine Anvil), e transfere o **Scanner de Memória** para o **VORTEX Engineering Studio**.

## 2. Reestruturação da Navegação (`GameDetailView`)

| Aba | Conteúdo |
|---|---|
| **0. Visão Geral** | KPIs reais (mods instalados, trainers disponíveis, dependências pendentes, compatibilidade/engine), alertas reais e atalhos rápidos. |
| **1. Mods** | Sub-abas **Mods Instalados** (com *Importação Inteligente*) e **Catálogo Nexus Mods** (pesquisa, filtros por categoria real, ordenação, detalhes, download autorizado e cache offline). |
| **2. Trainers** | Workspace dedicado de trainers e controles dinâmicos — **estritamente separado** da instalação de mods. |
| **3. Dependências** | Scanner e tabela do `DependencyManager` com links oficiais (sem redistribuir binários de terceiros). |
| **4. Arquivos e Instalação** | Resumo PE/SHA-256/engine/configs, varredura rápida (`GameFileAnalyzer`) e histórico `mod_install_history` com rollback em 1 clique. |
| **5. Saves** | Snapshots ZIP e restauração segura com backup automático. |
| **6. Mapas e Guias** | Mapas interativos com pinos categorizados e guias Markdown. |

O `ScannerPanel` foi movido integralmente (sem perda de código) para a aba **Scanner de Memória** dentro do **VORTEX Engineering Studio** (`StudioView`).

## 3. Integração Oficial Nexus Mods (`services/nexus_client.py`)

- **Endpoints oficiais utilizados:**
  - `POST https://api.nexusmods.com/v2/graphql` — leitura pública de metadados de jogos (`game`), pesquisa (`mods`), detalhes (`description`), requisitos (`nexusRequirements`, `dlcRequirements`) e arquivos (`modFiles`).
  - `GET https://api.nexusmods.com/v1/users/validate.json` — validação da chave API pessoal.
  - `GET https://api.nexusmods.com/v1/games/{domain}.json` — categorias oficiais quando autenticado (caso contrário, exibe apenas categorias realmente observadas no cache).
  - `GET https://api.nexusmods.com/v1/games/{domain}/mods/{mod_id}/files/{file_id}/download_link.json` — links CDN autorizados.
- **Armazenamento seguro da chave API:** `NexusCredentialStore` protege a chave pessoal do usuário via **Windows DPAPI** (`crypt32.dll` `CryptProtectData`/`CryptUnprotectData`) em `%LOCALAPPDATA%\Vortex\keys\nexus_api.dpapi`. Nenhuma chave é embutida no código ou no Git.
- **Offline-first:** todos os resultados e arquivos consultados são cacheados no SQLite (`external_mods`, `external_mod_files`). Quando offline, o catálogo continua navegável com aviso explícito de modo cache.
- **Limitações honestas:**
  - Não realiza scraping HTML nem usa endpoints privados.
  - Downloads diretos via REST v1 exigem chave API pessoal do usuário e conta **Nexus Premium** (ou link `nxm://` com `key` e `expires`). Para contas gratuitas, o VORTEX oferece botão **Abrir no Nexus** + **Importação Inteligente**.
  - Limite de segurança de **250 MB** por download em streaming com SHA-256; nenhum arquivo baixado é executado automaticamente.

## 4. Adaptador Assassin's Creed Odyssey, Dependências e Instalador Inteligente

- **Domínio Nexus verificado:** `assassinscreedodyssey` (game ID numérico `2610`, Steam AppID `812140`).
- **Formatos reconhecidos pelo `SmartModInstaller`:**
  - `.forger2` → `ForgerPatches/` (dependência: *Forger Patch Manager*).
  - `.dds` → `ResoRep/modded/` (dependência: *Resorep*).
  - `.forge` / `.data` e `dlc_XX/` → raiz/estrutura modular com backup obrigatório.
  - `Extracted/` → estrutura de *AnvilToolkit*.
  - `fomod/ModuleConfig.xml` → parser XML seguro com prévia de passos e mapeamentos.
  - `.asi` → `scripts/` (dependência: *Ultimate ASI Loader*).
  - `ACOdyssey.ini` → roteado para `Documents\Assassin's Creed Odyssey` via prefixo `@abs:`.
  - `.zip` → proteção contra *zip-slip* (POSIX e Windows), *symlinks* e *zip-bomb* (`100x` / `500 MB` / `5.000` entradas).
- **Segurança & Rollback:**
  - Extensões executáveis diretas (`.exe`, `.bat`, `.cmd`, `.ps1`, `.vbs`, `.scr`, `.sys`) são **bloqueadas** automaticamente.
  - Confirmação explícita obrigatória (`InstallConfirmDialog`) exibindo formato, destino, SHA-256, risco, dependências ausentes, conflitos e estratégia de backup.
  - Proteção de arquivos compartilhados: impede desinstalar um mod enquanto outro mod ativo referencia o mesmo arquivo.
  - **Proveniência honesta:** toda instalação registra `evidence_stage="real_install"` e `compat_status="unconfirmed"` na tabela `mod_provenance` — instalar um arquivo nunca marca automaticamente um mod como compatível em execução real.

## 5. Esquema SQLite v5 (27 Tabelas)

Foram adicionadas **5 novas tabelas** (com migração incremental automática e backup JSON v5):
- `external_mods`
- `external_mod_files`
- `mod_dependencies`
- `mod_install_history`
- `mod_provenance`

## 6. Validação Automatizada

Execute:
```powershell
.\.venv\Scripts\pytest.exe tests/test_nexus_and_aco_installer.py -v
```
Cobre resolução de domínio, cofre DPAPI, mock HTTP GraphQL v2 (pesquisa/detalhes/arquivos/categorias/401/403/cache offline), smoke test real read-only contra `api.nexusmods.com`, detecção de dependências ACO, formatos `.forger2`/`.dds`/FOMOD/`.forge`, rollback byte-a-byte, proteção de arquivos compartilhados, bloqueio de `.exe`/zip-slip/symlink/zip-bomb, migração SQLite para 27 tabelas, UI de 7 abas + realocação do Scanner e paridade `pt_BR`/`en_US`.
