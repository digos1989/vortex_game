# VORTEX — Offline PC Gaming Control Platform

**VORTEX** é uma aplicação desktop independente para Windows, **100% local e sem telemetria**, construída com Python e **PySide6-Essentials (Qt6 nativo)** sob o Design System **Dark Fusion** (preto profundo, grafite, roxo elétrico e estados semânticos independentes).

## Destaques

- **Central de Controle (Dashboard):** Visão instantânea de jogos disponíveis, favoritos, trainers ativos, mods instalados (com alerta de conflitos), tempo de sessão, telemetria de CPU/RAM/GPU e acesso rápido aos módulos.
- **Design System Dark Fusion:** Tokens centralizados em `src/vortex/ui/theme.py`, ícones vetoriais supersampled (`icons.py`) e componentes reutilizáveis (`PageHeader`, `StatCard`, `StatusBadge`, `EmptyState`).
- **100% Offline & Privado:** Zero contas, zero nuvem, zero telemetria. Todos os dados ficam em `%LOCALAPPDATA%\Vortex` (ou `./data` criando `portable.flag` ao lado do `Vortex.exe`).
- **Multilíngue (i18n) Sem Reiniciar:** Suporte completo a **Português (Brasil) `pt-BR`** e **English (United States) `en-US`**, detecção automática do idioma do Windows, troca instantânea em *Configurações → Geral → Idioma* e formatação regional de números/datas/tamanhos. Consulte [src/vortex/localization/README.md](src/vortex/localization/README.md).
- **Módulos Completos:**
  - **Biblioteca:** Detecção automática Steam, Epic Games, GOG, Ubisoft e pastas personalizadas, capas offline, pesquisa, filtros, ordenação e favoritos.
  - **Trainers & Precision Mods:** `toggle_freeze`, `precision_slider`, `set_value`, `increment`, ponteiros multinível, perfis com auto-aplicar, importação `.CT` e `.vortex-trainer.json`.
  - **Scanner de Memória:** `exact`, `range`, `changed`, `unchanged`, `increased`, `decreased` e **AoB (`??`)**, edição por duplo clique e adição direta ao trainer.
  - **Gerenciador de Saves:** Snapshots ZIP manuais, diálogo de confirmação e backup automático pré-restauração.
  - **Gerenciador de Mods Locais:** Deploy de `.zip`/pastas, detecção automática de conflitos de sobreposição, backup de arquivos originais e *rollback* limpo.
  - **Mapas Interativos & Guias Markdown:** Zoom (`+`/`−`), ajuste de tela, pan, pinos categorizados com checklist e anotações locais.
  - **Overlays Nativos & Atalhos Globais:** Overlay interativo (`Alt+W`) e HUD compacto *click-through* (`Alt+H`).
  - **Controle Remoto LAN (Offline):** Servidor HTTP local opcional com interface mobile touch Dark Fusion e QR Code offline (`segno`).
  - **Segurança Single-Player:** Blocklist explícita contra anti-cheats/jogos competitivos + alvo **Sandbox Target** em *Configurações → Segurança e Diagnósticos*.

## Executar pelo Código-Fonte

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m vortex.main
```

## Testes Automatizados & Auditoria

```powershell
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\python.exe scripts\audit_repo.py
```

## Compilar Executável Independente (`Vortex.exe`)

```powershell
.\.venv\Scripts\python.exe scripts\build_exe.py
```

Saída: `dist\Vortex\Vortex.exe`.

## Documentação

- [docs/01_VISAO_GERAL_VORTEX.md](docs/01_VISAO_GERAL_VORTEX.md) — Visão geral do produto, Design System Dark Fusion, módulos e decisões técnicas.
- [docs/02_ARQUITETURA_E_REQUISITOS.md](docs/02_ARQUITETURA_E_REQUISITOS.md) — Arquitetura modular, esquema SQLite, contratos Win32 e empacotamento.
