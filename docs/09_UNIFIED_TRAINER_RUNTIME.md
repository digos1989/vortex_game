# VORTEX — Unified Trainer Runtime & Control Center

## 1. Visão Geral

Esta evolução implementa o **VORTEX Unified Trainer Runtime & Control Center** (`src/vortex/runtime/`), permitindo inspecionar, importar, isolar, executar e controlar trainers de múltiplas origens por uma interface unificada dentro da aba **Trainers**, preservando integralmente a integração Nexus Mods, o `SmartModInstaller`, o `DependencyManager`, o `StudioView`, os idiomas `pt_BR`/`en_US` e o banco de dados SQLite.

## 2. Auditoria dos 6 Trainers Existentes (`official_catalog.json`)

Todos os 6 pacotes embutidos em `src/vortex/data/official_catalog.json` são definições declarativas `vortex-trainer-pkg-v2` com hash SHA-256 canônico e sem assinatura Ed25519 (`trust_level=local_verified`, origem `official_bundled`):

| ID | Jogo | Versão | Endereços | Compatibilidade Honesta |
|---|---|---|---|---|
| `vortex_sandbox_official` | VORTEX Sandbox Target | 2.0.0 | `0x0` (preenchidos em teste) | `compatible` (`*`) — validado em laboratório com subprocesso |
| `aco_singleplayer_pack` | Assassin's Creed Odyssey (812140) | 1.0.0 | `0x0` (placeholders) | `unconfirmed` |
| `rdr2_story_pack` | Red Dead Redemption 2 (1174180) | 1.0.0 | `0x0` (placeholders) | `unconfirmed` |
| `cyberpunk2077_pack` | Cyberpunk 2077 (1091500) | 1.0.0 | `0x0` (placeholders) | `unconfirmed` |
| `eldenring_offline_pack` | ELDEN RING (1245620) | 1.0.0 | `0x0` (placeholders) | `unconfirmed` |
| `hollowknight_pack` | Hollow Knight (367520) | 1.0.0 | `0x0` (placeholders) | `unconfirmed` |

## 3. Matriz Técnica de Integração (5 Níveis)

| Tipo de Conteúdo | Modo de Integração | Comportamento no VORTEX |
|---|---|---|
| Pacote `vortex-trainer-pkg-v2` / API documentada | `native_api` | Controles nativos via `NativeVortexAdapter` com restauração de valor original |
| Worker isolado `vortex-ipc-trainer-v1` (JSON-RPC stdio) | `script_adapter` | Subprocesso isolado via `IsolatedIpcWorkerAdapter` com timeout e recuperação de falha |
| Tabela `.CT` (XML) ou JSON legado `v1` | `table_parser` | Parser somente leitura (blocos Lua/AutoAssembler são sinalizados e **nunca** executados) |
| Executável independente (`.exe`) | `managed_external` | Lançamento externo gerenciado (`ManagedExternalExeAdapter`) após aprovação explícita e verificação SHA-256; controles internos marcados honestamente como `unsupported` |
| Formato desconhecido / sem interface identificável | `classified_only` | Apenas classificação e auditoria de risco; sem execução automática |

## 4. Arquitetura (`src/vortex/runtime/`)

```text
Interface VORTEX (GameDetailView / Trainers Tab)
        │
        ▼
VortexTrainerBridge (protocolo único + guarda de fechamento + auditoria SQLite + detecção de conflitos de atalho)
        │
        ├── NativeVortexAdapter      → TrainerEngine + TrainerRuntimeController + CompatibilityEngine
        ├── IsolatedIpcWorkerAdapter → Subprocesso isolado JSON-RPC stdin/stdout (timeout + crash recovery)
        └── ManagedExternalExeAdapter→ Processo externo .exe com verificação SHA-256 e bloqueio de duplicatas
```

### 10 Estados Canônicos
`available`, `ready`, `waiting_game`, `connected`, `enabled`, `disabled`, `incompatible`, `init_failed`, `comm_failed`, `unsupported`.

**Regra de ferro:** a interface nunca exibe um controle como `ON` antes da confirmação real do runtime.

### 4 Níveis de Evidência de Compatibilidade
`author_declared` · `analyzed` · `lab_validated` · `real_game_validated`.

## 5. Fontes Universais de Trainers & Política de Acesso

| Fonte | API Oficial | Busca | DL Direto | Política |
|---|---|---|---|---|
| **VORTEX Local Catalog** | Sim (local) | Sim | Não | 100% offline |
| **Nexus Mods** | Sim (GraphQL v2) | Sim | Não (exige API Key + Premium/`nxm://`) | Sem scraping HTML |
| **GameCopyWorld** | Não | Não | Não | Assistido pelo navegador (sem scraping) |
| **Trainers City** | Não | Não | Não | Assistido pelo navegador (sem scraping) |
| **MegaGames** | Não | Não | Não | Assistido pelo navegador (sem scraping) |
| **GGMania** | Não | Não | Não | Assistido pelo navegador (sem scraping) |

**Deduplicação estrita:** agrupa apenas registros com **SHA-256 idêntico** ou tupla exata `(nome, autor, versão, tamanho > 0)`. Nomes semelhantes nunca são fundidos.

## 6. Correção Real Comprovada no Nexus GraphQL v2

Durante a inspeção read-only para Assassin's Creed Odyssey, identificamos e corrigimos um bug real em `NexusModsClient.get_mod_details()`:
- A API v2 exige `gameId` (como `String!`) e `modId` (como `String!`) ao filtrar `mods(...)`.
- Corrigido resolvendo `game(domainName:)` primeiro e validado ao vivo contra `modId=389` (*Assassin's Creed Odyssey Trainer*, autor `hex`, v1.1).

## 7. Caso Real — Assassin's Creed Odyssey (Steam AppID `812140`)

- **Instalação real verificada em modo somente leitura:** `F:\SteamLibrary\steamapps\common\Assassins Creed Odyssey\ACOdyssey.exe` (`286.453.072` bytes, `x64`, engine Anvil, 40+ pastas `dlc_XX`, strings de versão PE vazias, entropia `.pdata` ~7,94).
- **Resultados honestos:**
  - Fluxo completo de execução e restauração de memória foi **validado em laboratório** com `tests/test_target_dummy.py` e com o worker isolado `ipc_worker_sample.py` (incluindo timeout e crash recovery).
  - Para `ACOdyssey.exe`, nenhum trainer comercial executável foi baixado/executado automaticamente por motivos de segurança, licença e ausência de API interna documentada. Os metadados do Nexus Mods (`modId=389`, `493`, `251`, `520`) foram consultados exclusivamente em modo leitura.
  - Portanto, a compatibilidade do `aco_singleplayer_pack` permanece honestamente classificada como **`unconfirmed`** / **`author_declared`**.

## 8. Esquema SQLite v6 (29 Tabelas)

Adicionadas 2 tabelas incrementais com backup/restore JSON `schema_version: 6`:
- `external_trainer_entries` — catálogo universal deduplicado.
- `trainer_feature_prefs` — preferências de usuário por recurso (`pinned`, `favorite`, `custom_hotkey`).

## 9. Testes Executados

Execute `PYTHONPATH=src .\.venv\Scripts\pytest.exe tests/test_unified_trainer_runtime.py -v`.
Cobertura por categoria: `[Unit]`, `[Fixture]`, `[Subprocess]`, `[Integration]` e `[RealGame-ReadOnly]`.
