# VORTEX — Integração Real de Trainers e Validação (Assassin's Creed Odyssey)

## 1. Resumo dos 18 Pontos de Auditoria e Validação

| # | Item | Resultado Verificado |
|---|---|---|
| 1 | **Trainer / Adaptador selecionado** | `ACOdysseyTrainerAdapter` (`src/vortex/runtime/aco_adapter.py`) + inspeção read-only dos candidatos reais do Nexus Mods (`modId=389`, `493`, `251`, `520`) |
| 2 | **Origem e versão** | Steam AppID `812140`, **Steam BuildID `17083392`** (`appmanifest_812140.acf`, 85,8 GB) |
| 3 | **Estrutura dos arquivos (real)** | `F:\SteamLibrary\steamapps\common\Assassins Creed Odyssey\ACOdyssey.exe` (`286.453.072 bytes`, `x64`), 40+ pastas `dlc_XX`, `ACOdyssey.ini` (`1.318 bytes`) |
| 4 | **Motor identificado** | **Anvil** (PE sem strings de versão, entropia `.pdata` ~7,94) |
| 5 | **Método de integração** | `native_api` para controles verificáveis e reversíveis (`ACOdysseyTrainerAdapter`); `managed_external` para `.exe` fechados com perfil opcional de atalhos (`hotkey_profile`); `table_parser` para `.CT` |
| 6 | **Adaptador implementado** | `ACOdysseyTrainerAdapter(BaseTrainerAdapter)` — **sem** criar runtime paralelo |
| 7 | **Recursos identificados (6 reais)** | `High CPU Priority Boost` (`F1`), `Disable Bloom` (`F2`), `Disable Depth of Field` (`F3`), `Disable VSync` (`F4`), `FPS Limit Target` (`F5`, 30–240), `Crowd Density` (`F6`, 0–4) |
| 8 | **Recursos efetivamente controlados** | Todos os 6 recursos possuem leitura de confirmação (*read-back verify*) antes de marcar `STATE_ENABLED` e rollback exato byte-a-byte |
| 9 | **Testes de laboratório** | Aprovados com cópia isolada do `ACOdyssey.ini` real, subprocesso real Windows para `psutil.Process.nice()`, IPC worker (`timeout` e `crash recovery`) e `test_target_dummy.py` |
| 10 | **Testes no jogo real** | **Inspeção somente leitura executada** (`ACOdyssey.exe`, `appmanifest_812140.acf`, `ACOdyssey.ini` e metadados Nexus). **O jogo não estava aberto durante esta sessão**, portanto nenhuma escrita foi feita no `ACOdyssey.ini` vivo nem em memória de `ACOdyssey.exe` |
| 11 | **Compatibilidade demonstrada** | `analyzed` (código/arquivos reais) e `lab_validated` (cópia isolada + subprocessos reais). **Não** promovido a `real_game_validated` sem sessão real aberta do usuário |
| 12 | **Limitações honestas** | Trainers `.exe` de terceiros (`hex` v1.1 `modId=389`, `LibertusRex` v2.5.1 `modId=493`) são executáveis fechados sem API pública nem IPC documentado, e exigem download manual/chave API Nexus Premium; nenhum código/executável foi baixado automaticamente |
| 13 | **Alterações no banco** | **Nenhuma.** SQLite v6 permanece intacto com **29 tabelas** |
| 14 | **Internacionalização** | Paridade 100% validada entre `pt_BR` e `en_US` (`validate_locales()["all_valid"] == True`) |
| 15 | **Suíte completa** | Ver seção de resultados no relatório final (`pytest -v`) |
| 16 | **Auditoria de higiene** | `scripts/audit_repo.py` + varredura dos novos arquivos (0 violações) |
| 17 | **Build independente** | `dist\Vortex\Vortex.exe` compilado e verificado em execução ao vivo |
| 18 | **Estado do Git** | Sem backup (conforme solicitado), **sem commit e sem push** |

## 2. Candidatos Reais Investigados para Assassin's Creed Odyssey

| Fonte / ID | Nome | Autor | Versão / Data | Tamanho | Classificação Técnica |
|---|---|---|---|---|---|
| Nexus `modId=389` | *Assassin's Creed Odyssey Trainer (+62) [1.5.3–1.5.6]* | `hex` | `1.1` (`2026-02-15`) | `8,55 MB` | `managed_external` (`.exe` fechado, sem API/IPC pública) |
| Nexus `modId=493` | *AC Odyssey Trainer 126 320* | `LibertusRex` | `2.5.1` (`2026-12-02`) | `2,34 MB` | `managed_external` (`.exe` portátil fechado) |
| Nexus `modId=251` | *AC Odyessy ultimate cheat table plus FOV* | `Deezbuggs` | `v20 / 8` (`2026-06-05`) | `197 KB` | `table_parser` (`.CT` XML — scripts Lua/AutoAssembler nunca executados) |
| Nexus `modId=520` | *Mod Menu* | `Innocento` | `1.0.1` (`2026-12-11`) | `512 KB` | `script_adapter` (framework ASI/INI; requer *Ultimate ASI Loader*) |

## 3. Como Validar na Sessão Real de Assassin's Creed Odyssey

1. Abra o `Vortex.exe` → selecione **Assassin's Creed Odyssey** → aba **Trainers**.
2. No seletor **Motor**, escolha **Adaptador ACO (Engine e Processo)**.
3. Clique em **Jogar** (ou inicie o jogo pela Steam). O `VortexTrainerBridge` possui monitor leve de processo (`start_process_monitor`) para detectar `ACOdyssey.exe`.
4. Clique em **Conectar Processo** e ative **High CPU Priority Boost (`F1`)** ou os ajustes reversíveis de `ACOdyssey.ini` (`F2`–`F6`, com backup automático `.vortex.bak` e restauração exata ao desativar).
5. Opcionalmente, caso você baixe manualmente um trainer externo autorizado (ex.: `hex` v1.1 ou `.CT`), use **Importar Trainer...** para inspecionar SHA-256, assinatura Authenticode, imports de rede e executar em modo isolado/gerenciado.
