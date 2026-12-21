# Auditoria de Engenharia e Ambiente — VORTEX

Data: 2026-12-21  
Escopo: Inventário técnico do repositório, dependências Python, ferramentas disponíveis no sistema, estrutura observável dos jogos locais e estratégia de integração do **VORTEX Engineering Studio**.

---

## 1. Inventário do Projeto (`vortex/`)

- **Aplicação:** VORTEX (`Python 3.14.5` + `PySide6-Essentials 6.12.1` + `SQLite WAL`).
- **Armazenamento local:** `%LOCALAPPDATA%\Vortex\vortex.db` (ou `./data/vortex.db` em modo portátil via `portable.flag`).
- **Pacotes/dados declarativos existentes no repositório:**
  - `src/vortex/data/official_catalog.json` (`19.866 bytes`, 6 pacotes `vortex-trainer-pkg-v2` com hash SHA-256 canônico).
  - `src/vortex/data/mod_suggestions.json` (`8.850 bytes`, sugestões offline bilíngues).
  - `src/vortex/localization/locales/en_US.json` (`25.606 bytes`, 535 chaves) e `pt_BR.json` (`27.488 bytes`, 535 chaves).
- **Arquivos compactados externos:** Nenhum arquivo `.zip`/`.rar`/`.7z`/`.ct` de mods ou trainers de terceiros foi encontrado dentro do repositório. Os backups ZIP ficam armazenados fora do Git.
- **Alvo de laboratório integrado:** `tests/test_target_dummy.py` (processo real isolado com variáveis em memória e assinatura AoB para validação segura sem modificar jogos comerciais).

---

## 2. Bibliotecas Python Instaladas (`.venv`)

| Pacote | Versão | Uso no Engineering Studio |
|---|---|---|
| `PySide6_Essentials` | `6.12.1` | Interface Dark Fusion do Engineering Studio |
| `pefile` | `2024.8.26` | Inspeção estática real de cabeçalhos PE, arquitetura, subsystem, seções, entropia de Shannon e DLLs importadas |
| `psutil` | `7.2.2` | Enumeração de processos, paths, memória e CPU |
| `segno` | `1.6.6` | QR Code offline do LAN Remote |
| `pyinstaller` | `6.22.3` | Empacotamento independente `Vortex.exe` |
| `pytest` | `9.2.0` | Suíte de validação automatizada e testes E2E de laboratório |

**Dependências novas instaladas:** Nenhuma. A assinatura criptográfica **RFC 8032 Ed25519** é implementada em Python puro sobre `hashlib.sha512` e `secrets` da biblioteca padrão (zero dependências nativas extras e compatibilidade total com PyInstaller).

---

## 3. Ferramentas Disponíveis no Sistema

| Ferramenta | Status | Oportunidade de Integração |
|---|---|---|
| `python` (`3.14.5`) | Disponível | Execução de módulos, testes e scripts |
| `git` | Disponível | Controle de versão e auditoria pré-push (`scripts/audit_repo.py`) |
| `dotnet` (runtimes) | Disponível | Suporte futuro a plugins/mods gerenciados (.NET/Unity) |
| `node` / `npm` | Disponível | Não requerido pela arquitetura nativa |
| `nvidia-smi` | Disponível | Telemetria de GPU/VRAM/Temperatura |
| Compiladores C/C++ / Ghidra / x64dbg / Cheat Engine | Não instalados | Não requeridos; análise PE usa `pefile` e memória usa Win32 `ctypes` user-mode |

---

## 4. Estrutura Observável dos Jogos Instalados (Apenas Leitura Estrutural)

1. **Red Dead Redemption 2** (`Steam`, AppID `1174180`)
   - Layout observado: arquivos de contêiner RAGE (`.rpf`: `anim_0.rpf`, `appdata0_update.rpf`, `common_0.rpf`, `data_0.rpf`, `hd_0.rpf`), DLLs gráficas (`dxilconv7.dll`, `ffx_fsr2_api_dx12_x64.dll`, `ffx_fsr2_api_vk_x64.dll`, `amd_ags_x64.dll`).
   - Implicação técnica: contêineres `.rpf` são binários proprietários — o `GameFileAnalyzer` faz apenas catalogação e inspeção de cabeçalho/metadados (sem bypass de DRM ou extração não autorizada).
2. **Assassin's Creed Odyssey** (`Steam`, AppID `812140`)
   - Layout observado: executável `ACOdyssey.exe`, subdiretórios modulares `benchmark/` e `dlc_14`…`dlc_28`.
   - Implicação técnica: engine Anvil com conteúdo modular empacotado; não afirmar modificabilidade de runtime sem descobertas validadas e build/hash correspondentes.

---

## 5. Separação das Disciplinas de Engenharia

O **VORTEX Engineering Studio** diferencia explicitamente cinco atividades:

1. **Extração de recursos (`resource_extraction`):** cópia somente leitura de formatos abertos/autorizados (`.json`, `.ini`, `.cfg`, `.xml`, `.zip`) com registro de SHA-256, origem e licença.
2. **Criação de mods (`mod_creation`):** geração de pacotes declarativos e patches reversíveis com manifesto `vortex-mod-manifest.json` gerenciados via `ModManager` (backup vanilla + rollback).
3. **Criação de trainers (`trainer_creation`):** geração de pacotes `vortex-trainer-pkg-v2` somente a partir de descobertas de memória com estado `verified`, hash SHA-256 canônico e assinatura digital Ed25519 opcional/verificável.
4. **Modificação de arquivos (`file_modification`):** aplicação reversível de arquivos em diretórios do jogo via backup prévio.
5. **Modificação de memória (`memory_modification`):** leitura/escrita user-mode em processos single-player autorizados com `SafetyGuard`, guarda de processo e restauração do valor original.

---

## 6. Estratégia de Segurança e Autenticidade Criptográfica

- **Integridade vs. Autoria:** SHA-256 garante que o pacote não foi adulterado, mas não comprova quem o criou.
- **Assinatura Ed25519 (RFC 8032):** módulo próprio `src/vortex/core/crypto.py` com registro de chaves públicas confiáveis na tabela SQLite `trusted_keys` e chave privada local armazenada fora do Git em `%LOCALAPPDATA%\Vortex\keys\`.
- **Inspeção de importações externas:** `ContentImportInspector` opera somente leitura, bloqueia zip-slip, sinaliza executáveis/DLLs/scripts como risco bloqueado, verifica licenças/atribuição e registra auditoria em `import_audits`.
- **Limitações declaradas:** não há descompilação de código proprietário, unpacking de binários protegidos, injeção de DLL, drivers de kernel ou bypass de anti-cheat.
