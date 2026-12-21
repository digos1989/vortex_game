# Visão Geral do Produto — VORTEX

O **VORTEX** é uma plataforma desktop independente de controle, personalização e monitoramento para jogos **single-player** de PC no Windows. Projetado com filosofia **100% local e offline**, o VORTEX reúne gerenciamento de bibliotecas, trainers de precisão, scanner de memória, gerenciamento de saves e mods, mapas interativos, guias locais, telemetria de hardware e controle remoto via LAN em uma única interface moderna.

---

## 1. Design System — DARK FUSION

A interface do VORTEX adota a identidade visual **Dark Fusion**, combinando sofisticação minimalista em tons de preto e grafite com destaques estratégicos em roxo elétrico e violeta:

- **Fundos em camadas:** `#08070D` (principal), `#100E18` (secundário/sidebar), `#15121E` (superfície), `#1B1726` (elevada), `#241D32` (hover).
- **Identidade roxa:** `#8B5CF6` (primária), `#A78BFA` (violeta secundário), `#D8B4FE` (destaque neon), `#6D28D9` (roxo profundo).
- **Hierarquia tipográfica:** `#F5F3FA` (principal), `#B4ADBF` (secundário), `#827A8D` (auxiliar).
- **Estados semânticos independentes:** `#34D399` (sucesso), `#FBBF24` (atenção), `#F87171` (erro), `#60A5FA` (informação).
- **Acessibilidade:** nenhum estado depende apenas de cor — badges combinam símbolo, texto e cor semântica.

## 2. Módulos Integrados

| Módulo | Descrição |
|---|---|
| **Dashboard (Central de Controle)** | Resumo em tempo real da biblioteca, trainers ativos, mods instalados (com alerta de conflito), tempo de sessão, telemetria de CPU/RAM/GPU e acesso rápido. |
| **Biblioteca de Jogos** | Detecção automática de jogos locais (Steam, Epic, GOG, Ubisoft e pastas personalizadas), capas offline, pesquisa instantânea, filtros, ordenação e favoritos. |
| **Trainers & Precision Mods** | Controles `toggle_freeze`, `precision_slider`, `set_value` e `increment`, ponteiros multinível, perfis salvos com auto-aplicação, importação `.CT` e `.vortex-trainer.json`. |
| **Scanner de Memória** | Leitura/escrita user-mode 64-bit com modos `exact`, `range`, `changed`, `unchanged`, `increased`, `decreased` e padrões `AoB` com curingas (`??`). |
| **Gerenciador de Saves** | Snapshots ZIP manuais, confirmação explícita de restauração e backup automático de segurança antes de sobrescrever saves. |
| **Gerenciador de Mods Locais** | Instalação de pacotes `.zip` ou pastas com backup de arquivos originais, detecção real de conflitos de sobreposição e reversão limpa. |
| **Mapas Interativos & Guias** | Canvas offline com zoom (`+`/`−`), ajuste de enquadramento, pan, marcadores categorizados com filtro e editor Markdown por jogo. |
| **Monitor de Desempenho** | Gráficos sparkline em tempo real de CPU, RAM e GPU/VRAM/Temperatura (`nvidia-smi`), além de gerenciamento de prioridade de processos. |
| **Overlays Nativos** | Painel interativo translúcido (`Alt+W`) e HUD compacto *click-through* (`Alt+H`) via `RegisterHotKey` (`WM_HOTKEY`). |
| **Controle Remoto LAN** | Servidor HTTP local opcional (desligado por padrão) com interface mobile touch responsiva e QR Code offline (`segno`). |
| **Segurança Single-Player** | Bloqueio explícito contra processos anti-cheat e títulos competitivos online, operando exclusivamente em modo usuário. |
| **Multilíngue (i18n)** | Suporte completo a **Português (Brasil)** e **Inglês (EUA)** com detecção automática, formatação regional e troca instantânea sem reiniciar. |

## 3. Desempenho Nativo

Por utilizar **PySide6-Essentials (Qt6 C++ nativo)** em um processo único com guarda *single-instance*, o VORTEX mantém baixo uso de memória (~105–135 MB em repouso), consumo mínimo de CPU (< 0,5% em repouso) e inicialização rápida, evitando interferências durante sessões de jogo.

## 4. Limitações Técnicas Conhecidas

1. **Tela Cheia Exclusiva (*Exclusive Fullscreen*):** jogos antigos em modo exclusivo podem ficar acima de janelas Qt6 sem injeção de DLL DirectX. Para manter segurança e ausência de injeção, recomenda-se **Janela sem Bordas (*Borderless Windowed*)**.
2. **Telemetria de GPU:** a leitura de utilização, VRAM e temperatura utiliza `nvidia-smi` sem janela (`CREATE_NO_WINDOW`) em GPUs NVIDIA; em outros sistemas degrada graciosamente para CPU/RAM/processo.
3. **Mapas Offline:** marcadores e guias são armazenados localmente em SQLite sem dependência de serviços externos ou coordenadas GPS proprietárias.
