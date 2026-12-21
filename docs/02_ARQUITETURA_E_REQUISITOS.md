# Arquitetura e Requisitos Técnicos — VORTEX

## 1. Visão Arquitetural

```
vortex/
├── assets/                 # Ícones SVG, PNG e ICO gerados via QPainter
├── docs/                   # Visão geral do produto e arquitetura
├── scripts/                # Geração de ícones e empacotamento PyInstaller
├── src/vortex/
│   ├── core/               # Config, Logger, Models, Database (SQLite), SafetyGuard
│   ├── localization/       # i18n: LanguageManager, tr(), formatadores e catálogos JSON (pt_BR, en_US)
│   ├── win32/              # Processos, Memória/Scanner 64-bit, Hotkeys WM_HOTKEY, WindowTracker, Ícones
│   ├── services/           # GameScanner, TrainerEngine (+ .CT), SaveManager, ModManager, Telemetry, LanRemote
│   └── ui/                 # Tema Obsidian, Widgets reutilizáveis, Views, Overlays, Tray, MainWindow
└── tests/                  # Suíte pytest + alvo sandbox real de teste de memória
```

## 2. Contrato de Dados (SQLite WAL + Chaves Estrangeiras)

Armazenado em `%LOCALAPPDATA%\Vortex\vortex.db` (ou `.\data\vortex.db` em modo portátil via `portable.flag`):

- `games` — biblioteca detectada/customizada, URIs, capas offline, pasta de saves/mods, tempo de jogo e perfil auto-aplicável.
- `trainer_mods` — entradas de trainer por jogo (`mod_type`, `value_type`, `address_expr`, `target_value`, `min/max/step`, `hotkey`, `enabled`).
- `trainer_profiles` — snapshots de estados de mods em JSON (`is_default`).
- `save_snapshots` — metadados dos arquivos ZIP de backup de saves.
- `local_mods` — metadados, diretório alvo e manifesto JSON de arquivos implantados com suporte a rollback.
- `map_assets` — imagens locais de mapas importadas por jogo.
- `map_pins` — coordenadas normalizadas `(x_norm, y_norm)`, categoria, título, notas e flag `completed`.
- `guide_notes` — guias/anotações em Markdown por jogo.

## 3. Contratos Win32 Críticos (x64)

- Todas as funções `ctypes.WinDLL` (`kernel32`, `user32`) declaram explicitamente `argtypes` e `restype` (`c_void_p`, `c_size_t`, `wintypes.HANDLE`, `wintypes.DWORD`) para impedir truncamento de ponteiros de 64 bits.
- `MEMORY_BASIC_INFORMATION` em Windows x64 possui exatamente **48 bytes** (validado via `assert ctypes.sizeof(...) == 48`).
- `OpenProcess` solicita apenas permissões user-mode: `PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION | PROCESS_QUERY_INFORMATION`, sempre precedido pela validação do `SafetyGuard`.
- Nenhuma chamada a `CreateRemoteThread`, `WriteProcessMemory` de shellcode ou drivers kernel.
- `MemoryScanner` lê regiões `MEM_COMMIT` graváveis em blocos de até 32 MB, ignora `PAGE_GUARD`/`PAGE_NOACCESS`, usa `array('Q')` para armazenar até 250.000 endereços com baixo consumo de RAM e executa em `QThread` separada.
- `GlobalHotkeyManager` implementa `QAbstractNativeEventFilter` filtrando `WM_HOTKEY (0x0312)` com `MOD_NOREPEAT`.

## 4. Concorrência e Desempenho

- **Loop de Freeze:** `QTimer` na thread principal (intervalo configurável, padrão 150 ms). **Permanece parado** quando nenhum mod `toggle_freeze` está ativo.
- **Telemetria:** `QTimer` (padrão 1000 ms). Coleta `nvidia-smi` em thread auxiliar ou com timeout curto e `CREATE_NO_WINDOW`. Pausa automaticamente quando a janela está oculta e o HUD compacto está desligado.
- **LAN Remote:** `ThreadingHTTPServer` em thread daemon; comunica com `TrainerEngine` exclusivamente via sinais Qt (`Qt.QueuedConnection`) para segurança de threads.
- **Single Instance:** `QLocalServer("vortex_single_instance_v1")` garante um único processo; segundas instâncias apenas ativam a janela existente e encerram.

## 5. Estratégia de Empacotamento e Distribuição

- Ambiente virtual isolado (`.venv`) contendo apenas: `PySide6-Essentials`, `psutil`, `segno`, `pyinstaller`, `pytest`.
- Empacotamento `PyInstaller --onedir --windowed --name VORTEX` gerando `dist\Vortex\Vortex.exe`.
- O executável carrega `assets/` e `diagnostics/test_target_dummy.py` localmente sem depender de Python instalado na máquina de destino.
