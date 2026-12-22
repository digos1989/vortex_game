# Arquitetura e Requisitos Técnicos — VORTEX

## 1. Visão Arquitetural

```text
vortex/
├── assets/                 # Logotipo oficial, ícones PNG e ICO
├── docs/                   # Visão geral, arquitetura e especificação de trainers v2
├── scripts/                # Geração de assets, auditoria Git e empacotamento PyInstaller
├── src/vortex/
│   ├── core/               # Config, Crypto (Ed25519), Logger, Models, Database (SQLite WAL), SafetyGuard
│   ├── data/               # official_catalog.json (v2) e mod_suggestions.json
│   ├── localization/       # i18n: LanguageManager, tr(), formatadores e JSON (pt_BR, en_US)
│   ├── win32/              # Processos, Memória/Scanner x64, PE Version/Hash/Unity, Hotkeys, WindowTracker
│   ├── studio/             # Engineering Studio: GameAnalyzer, FileAnalyzer, ModDiscovery, MemoryResearch,
│   │                       # ModGenerator, TrainerGenerator, ContentImportInspector, engines/, games/
│   ├── services/           # GameScanner, PackageValidator, CompatibilityEngine, CatalogManager,
│   │                       # TrainerRuntimeController, TrainerEngine, SaveManager, ModManager, Telemetry, LanRemote
│   └── ui/                 # Dark Fusion Theme, Widgets, Views (Dashboard, Library, GameDetail, Studio, Monitor, Remote, Settings)
└── tests/                  # Suíte pytest + alvo sandbox real de teste de memória
```

### Diagrama da Arquitetura Final

```mermaid
flowchart TD
    subgraph UI["Camada de Interface (PySide6 Dark Fusion + i18n)"]
        MW["MainWindow"]
        DV["DashboardView"]
        GDV["GameDetailView (Catálogo + 6 Controles Dinâmicos)"]
        SV["SettingsView (Fontes & Sync)"]
        OV["Overlay / HUD / LAN Remote"]
    end

    subgraph Platform["Plataforma Automática de Trainers"]
        CM["CatalogManager (Local + Sync Assíncrono)"]
        PV["PackageValidator (Schema v2 + SHA-256)"]
        CE["CompatibilityEngine (6 Estados Honestos)"]
        RT["TrainerRuntimeController (Guardas + Restore)"]
    end

    subgraph Core["Núcleo e Integração Windows (x64)"]
        DB["SQLite WAL (16 Tabelas)"]
        TE["TrainerEngine (Freeze Loop + Perfis + .CT)"]
        SG["SafetyGuard (Blocklist Anti-Cheat/Competitivo)"]
        PE["win32.pe_info (version.dll + SHA-256 + Unity)"]
        MEM["win32.memory (Read/Write + Scanner AoB)"]
    end

    subgraph Data["Dados Locais (100% Offline)"]
        OC["official_catalog.json"]
        REM["Fontes Opcionais (JSON Local / HTTPS)"]
    end

    MW --> DV
    MW --> GDV
    MW --> SV
    MW --> OV
    GDV --> CM
    GDV --> RT
    SV --> CM
    OC --> CM
    REM -.->|Opcional / Timeout 5s| CM
    CM --> PV
    CM --> DB
    RT --> CE
    RT --> SG
    RT --> TE
    CE --> PE
    CE --> DB
    TE --> MEM
    TE --> DB
```

## 2. Contrato de Dados (SQLite WAL + Chaves Estrangeiras)

Armazenado em `%LOCALAPPDATA%\Vortex\vortex.db` (ou `.\data\vortex.db` em modo portátil via `portable.flag`).

### Tabelas Principais (Biblioteca & Ferramentas)
- `games` — biblioteca detectada/customizada, URIs, capas offline, pasta de saves/mods, tempo de jogo e perfil auto-aplicável.
- `trainer_mods` — entradas de trainer por jogo (`mod_type`, `value_type`, `address_expr`, `target_value`, `min/max/step`, `hotkey`, `enabled`, `playstyle`, `pinned`).
- `trainer_profiles` — snapshots de estados de mods em JSON (`is_default`).
- `save_snapshots` — metadados dos arquivos ZIP de backup de saves.
- `local_mods` — metadados, diretório alvo e manifesto JSON de arquivos implantados com suporte a rollback.
- `map_assets` — imagens locais de mapas importadas por jogo.
- `map_pins` — coordenadas normalizadas `(x_norm, y_norm)`, categoria, título, notas e flag `completed`.
- `guide_notes` — guias/anotações em Markdown por jogo.

### Tabelas da Plataforma Automática de Trainers (Migração Incremental)
- `game_installations` — cache por `(exe_mtime, exe_size)` com versão PE (`file_version`/`product_version`), SHA-256 do executável, tipo de engine e framework de mods (`BepInEx`/`MelonLoader`).
- `content_sources` — fontes registradas (`bundled`, `local_file`, `remote_url`), status e horário da última sincronização.
- `catalog_trainers` — metadados de pacotes validados e payload JSON canônico.
- `trainer_versions` — histórico de versões, hashes/versões compatíveis e changelog por pacote.
- `compatibility_records` — último resultado honesto de avaliação (6 estados) e flag `allow_execution`.
- `installed_content` — associação entre jogos e pacotes de trainer instalados + IDs determinísticos dos `trainer_mods`.
- `download_history` — registro local de pacotes carregados/importados/sincronizados.
- `execution_history` — auditoria local de eventos de execução (`attach`, `detach`, `activate`, `deactivate`, `set_value`, `restore`, `blocked`).

### Tabelas do Engineering Studio (Migração Incremental v4 — 22 Tabelas)
- `engineering_reports` — relatórios técnicos por instalação (PE arch x86/x64/ARM64, subsystem, entropia, imports, adaptador de engine/frameworks, diff de versão).
- `memory_discoveries` — candidatos e descobertas validadas (`candidate`, `observed`, `verified`, `stale`, `rejected`) com histórico e evidências write-verify-restore.
- `generated_mods` — histórico e manifesto v2 SHA-256 de mods reversíveis gerados pelo `ModGenerator`.
- `import_audits` — auditoria somente leitura de importações externas (formato, SHA-256, licença, atribuição e nível de risco).
- `trusted_keys` — chaves públicas **Ed25519 (`cryptography`)** confiáveis com suporte a revogação (`revoked`, `revoked_reason`) e separação `official` vs `local_studio`.
- `extraction_records` — proveniência de recursos abertos extraídos pelo `GameFileAnalyzer` (hash original/saída, ferramenta, licença, origem, limitações).

### Tabelas da Integração Nexus Mods & Instalador Inteligente (Migração Incremental v5 — 27 Tabelas)
- `external_mods` — cache offline de mods consultados na API oficial Nexus GraphQL v2.
- `external_mod_files` — arquivos, versões, tamanhos e changelogs associados a cada mod externo.
- `mod_dependencies` — ecossistema detectado por jogo (`Forger Patch Manager`, `AnvilToolkit`, `Resorep`, `Ultimate ASI Loader`, `ACOdyssey.ini`, `ScriptHookRDR2`, `system.xml`).
- `mod_install_history` — histórico auditável de instalações, hashes originais/instalados, destino e rollback.
- `mod_provenance` — separação explícita entre `evidence_stage` (ex.: `real_install`) e `compat_status` (ex.: `unconfirmed`).

### Tabelas do Unified Trainer Runtime (Migração Incremental v6 — 29 Tabelas)
- `external_trainer_entries` — catálogo universal multi-fonte com chave canônica de deduplicação estrita (`sha256` ou `(nome, autor, versão, tamanho)`).
- `trainer_feature_prefs` — preferências por recurso (`pinned`, `favorite`, `custom_hotkey`) persistidas por jogo/trainer.

## 3. Contratos Win32 Críticos (x64)

- Todas as funções `ctypes.WinDLL` (`kernel32`, `user32`, `version`) declaram explicitamente `argtypes` e `restype` (`c_void_p`, `c_size_t`, `wintypes.HANDLE`, `wintypes.DWORD`) para impedir truncamento de ponteiros de 64 bits.
- `MEMORY_BASIC_INFORMATION` em Windows x64 possui exatamente **48 bytes** (validado via `assert ctypes.sizeof(...) == 48`).
- `OpenProcess` solicita apenas permissões user-mode: `PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION | PROCESS_QUERY_INFORMATION`, sempre precedido pela validação do `SafetyGuard` e verificação de processo correspondente no `TrainerRuntimeController`.
- Nenhuma chamada a `CreateRemoteThread`, injeção de DLL, shellcode ou drivers kernel.
- `win32.pe_info` extrai versão PE via `version.dll`, calcula SHA-256 em streaming e detecta jogos Unity (`UnityPlayer.dll`, `BepInEx`, `MelonLoader`).
- `MemoryScanner` lê regiões `MEM_COMMIT` graváveis em blocos de até 32 MB, ignora `PAGE_GUARD`/`PAGE_NOACCESS`, usa `array('Q')` para até 250.000 endereços e executa em `QThread` separada.
- `GlobalHotkeyManager` implementa `QAbstractNativeEventFilter` filtrando `WM_HOTKEY (0x0312)` com `MOD_NOREPEAT`.

## 4. Concorrência e Desempenho

- **Loop de Freeze:** `QTimer` na thread principal (intervalo configurável, padrão 150 ms). **Permanece parado** quando nenhum mod `toggle_freeze` está ativo.
- **Sync de Catálogo:** `QThread` dedicada (`_SyncWorker`) com timeout de 5 segundos por URL remota; falhas de rede não bloqueiam a interface nem o uso offline.
- **Telemetria:** `QTimer` (padrão 1000 ms). Coleta `nvidia-smi` com timeout curto e `CREATE_NO_WINDOW`. Pausa automaticamente quando a janela está oculta e o HUD compacto está desligado.
- **LAN Remote:** `ThreadingHTTPServer` em thread daemon; comunica com `TrainerEngine` exclusivamente via sinais Qt (`Qt.QueuedConnection`).
- **Single Instance:** `QLocalServer("vortex_single_instance_v1")` garante um único processo; segundas instâncias apenas ativam a janela existente e encerram.

## 5. Estratégia de Empacotamento e Distribuição

- Ambiente virtual isolado (`.venv`) contendo apenas: `PySide6-Essentials`, `psutil`, `segno`, `pyinstaller`, `pytest`.
- Empacotamento `PyInstaller --onedir --windowed --name VORTEX` gerando `dist\Vortex\Vortex.exe`.
- O executável carrega `assets/`, `data/official_catalog.json`, `data/mod_suggestions.json`, `localization/locales/` e `diagnostics/test_target_dummy.py` localmente sem depender de Python instalado na máquina de destino.
