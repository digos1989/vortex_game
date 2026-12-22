# VORTEX — Offline PC Gaming Control Platform

**VORTEX** é uma aplicação desktop independente para Windows, **100% local e sem telemetria**, construída com Python e **PySide6-Essentials (Qt6 nativo)** sob o Design System **Dark Fusion** (preto profundo, grafite, roxo elétrico e estados semânticos independentes).

## Destaques

- **Central de Controle (Dashboard):** Visão instantânea de jogos disponíveis, favoritos, trainers ativos, mods instalados (com alerta de conflitos), tempo de sessão, telemetria de CPU/RAM/GPU e acesso rápido aos módulos.
- **Design System Dark Fusion:** Tokens centralizados em `src/vortex/ui/theme.py`, ícones vetoriais supersampled (`icons.py`) e componentes reutilizáveis (`PageHeader`, `StatCard`, `StatusBadge`, `EmptyState`).
- **100% Offline & Privado:** Zero contas, zero nuvem, zero telemetria. Todos os dados ficam em `%LOCALAPPDATA%\Vortex` (ou `./data` criando `portable.flag` ao lado do `Vortex.exe`).
- **Multilíngue (i18n) Sem Reiniciar:** Suporte completo a **Português (Brasil) `pt-BR`** e **English (United States) `en-US`**, detecção automática do idioma do Windows, troca instantânea em *Configurações → Geral → Idioma* e formatação regional de números/datas/tamanhos. Consulte [src/vortex/localization/README.md](src/vortex/localization/README.md).
- **Módulos Completos:**
  - **Biblioteca:** Detecção automática Steam, Epic Games, GOG, Ubisoft e pastas personalizadas, capas offline, pesquisa, filtros, ordenação e favoritos.
  - **Plataforma Automática de Trainers (v2):** Catálogo local offline (`official_catalog.json`) + sincronização opcional em segundo plano, correspondência multifator, instalação/atualização/remoção em 1 clique, validação SHA-256 + assinaturas digitais **Ed25519 (RFC 8032)**, motor honesto de compatibilidade (7 estados incluindo `partial`), controles dinâmicos (`toggle`, `numeric`, `multiplier`, `quantity`, `choice`, `action`) e restauração segura de valores originais.
  - **VORTEX Engineering Studio:** Análise estática PE (`pefile`), detecção multi-engine (`Unity Mono/IL2CPP`, `Unreal`, `Godot`, `RPG Maker`, `RAGE`, `Anvil`, `Source`) e frameworks (`BepInEx`, `MelonLoader`, `UE4SS`, `ScriptHook`, `REFramework`), inspeção segura de arquivos, descoberta com evidências, pesquisa de memória com validação *write-verify-restore*, gerador de mods reversíveis (`ModGenerator`), gerador de trainers assinados (`TrainerGenerator`), auditoria somente leitura de importações (`ContentImportInspector`) e gestão de chaves Ed25519.
  - **Ferramentas Avançadas / Criadores:** Importação de pacotes `vortex-trainer-pkg-v2`, `.CT` e `.vortex-trainer.json`, perfis com auto-aplicar e `mod_suggestions.json`.
  - **Central de Jogo Ativo (7 abas) & Integração Nexus Mods:** Visão Geral, Mods (Instalados + Catálogo oficial Nexus GraphQL v2/REST v1 com cache offline e chave DPAPI), Trainers (**Unified Trainer Runtime & Control Center** com adaptadores nativo, IPC isolado e externo gerenciado, catálogo universal deduplicado, favoritos/busca e detecção de conflitos de atalho), Dependências (`DependencyManager`), Arquivos e Instalação (`SmartModInstaller` com rollback e proteção de arquivos compartilhados), Saves e Mapas/Guias. O Scanner de Memória reside no Engineering Studio.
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
- [docs/02_ARQUITETURA_E_REQUISITOS.md](docs/02_ARQUITETURA_E_REQUISITOS.md) — Arquitetura modular, diagrama final, esquema SQLite (29 tabelas), contratos Win32 e empacotamento.
- [docs/03_ESPECIFICACAO_TRAINERS.md](docs/03_ESPECIFICACAO_TRAINERS.md) — Especificação técnica para criadores de pacotes de trainer (`vortex-trainer-pkg-v2`).
- [docs/04_AUDITORIA_ENGENHARIA.md](docs/04_AUDITORIA_ENGENHARIA.md) — Inventário técnico do ambiente, ferramentas, estrutura dos jogos e estratégia Ed25519.
- [docs/05_ADVANCED_ENGINEERING_AUDIT.md](docs/05_ADVANCED_ENGINEERING_AUDIT.md) — Diagnóstico avançado de código, criptografia e prioridades técnicas.
- [docs/06_REAL_WORLD_VALIDATION.md](docs/06_REAL_WORLD_VALIDATION.md) — Validação real (RDR2, ACO e laboratório controlado) com hashes SHA-256 e provas de rollback.
- [docs/07_SECURITY_AUDIT.md](docs/07_SECURITY_AUDIT.md) — Matriz de auditoria de segurança (15 vetores auditados e mitigados).
- [docs/08_NEXUS_MODS_INTEGRATION.md](docs/08_NEXUS_MODS_INTEGRATION.md) — Integração oficial Nexus Mods, Central de 7 abas, DependencyManager e SmartModInstaller (ACO).
- [docs/09_UNIFIED_TRAINER_RUNTIME.md](docs/09_UNIFIED_TRAINER_RUNTIME.md) — Unified Trainer Runtime & Control Center, adaptadores (nativo/IPC/externo), fontes universais e relatório ACO.
- [docs/10_REAL_TRAINER_VALIDATION_ACO.md](docs/10_REAL_TRAINER_VALIDATION_ACO.md) — Integração real do `ACOdysseyTrainerAdapter`, Steam BuildID `17083392`, painel Dark Fusion 2 colunas e validação honesta.
