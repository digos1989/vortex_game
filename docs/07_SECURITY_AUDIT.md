# Auditoria de Segurança — VORTEX

Data: 2026-12-21  
Escopo: Revisão de todos os 15 vetores de risco no pipeline de criptografia, importação externa, extração de arquivos, deploy de mods e execução de trainers.

---

## Matriz de Vetores Auditados e Mitigações Implementadas

| # | Vetor de Risco | Mitigação Implementada | Módulo |
|---|---|---|---|
| 1 | **Zip-slip (POSIX `/` e Windows `\`)** | Normalização `\` → `/`, bloqueio de caminhos absolutos, `:`, `..` e checagem `target.relative_to(dest)` | `content_importer.py`, `file_analyzer.py`, `mod_manager.py` |
| 2 | **Path traversal em arquivos locais** | `resolve()` + `relative_to(root)` obrigatório antes de ler/extrair/patchar | `file_analyzer.py`, `mod_generator.py` |
| 3 | **Symlinks em arquivos ZIP / pastas** | Bloqueio do bit POSIX `0o120000` em `ZipInfo.external_attr` e `symlinks=False` em `copytree` | `content_importer.py`, `file_analyzer.py`, `mod_manager.py` |
| 4 | **Arquivos executáveis / DLLs / scripts** | Extensões `.exe`, `.dll`, `.bat`, `.cmd`, `.ps1`, `.vbs`, `.scr`, `.sys` marcadas como `blocked` e nunca executadas | `content_importer.py` |
| 5 | **Chaves executáveis em JSON v2** | Rejeição recursiva de `exec`, `script`, `code`, `eval`, `dll`, `shellcode`, `auto_inject`, `payload_b64`, `command`, `subprocess` | `package_validator.py` |
| 6 | **Pacotes adulterados / SHA-256 inválido** | Recálculo canônico (`sort_keys=True`, UTF-8); divergência rejeita o pacote | `package_validator.py` |
| 7 | **Assinaturas inválidas / algoritmo incompatível** | Verificação OpenSSL Ed25519 (`cryptography`); rejeita qualquer prefixo diferente de `ed25519:` | `crypto.py`, `package_validator.py` |
| 8 | **Chaves desconhecidas ou revogadas** | Suporte a `revoked=True` em SQLite `trusted_keys`; rejeição imediata de chaves revogadas ou desconhecidas (`require_signature=True`) | `crypto.py`, `package_validator.py` |
| 9 | **Elevação indevida de confiança** | Separação estrita: apenas `OFFICIAL_EMBEDDED_PUBLIC_KEYS` (`origin="official"`) gera `official_signed`; chaves locais geram `local_signed`. Metadados `trust_level`/`source_id` em JSON são ignorados | `crypto.py`, `package_validator.py` |
| 10 | **Armazenamento de chave privada oficial** | Nenhuma seed privada oficial reside no computador do usuário; apenas `%LOCALAPPDATA%\Vortex\keys\local_publisher.seed` (`origin="local_studio"`) | `crypto.py` |
| 11 | **Arquivos excessivamente grandes** | Limites explícitos: `MAX_JSON_BYTES = 20 MB`, `MAX_EXTRACT_FILE_BYTES = 100 MB`, `MAX_ZIP_BYTES = 250 MB` | `content_importer.py`, `file_analyzer.py` |
| 12 | **Expansão excessiva (Zip-bomb)** | Bloqueio de `> 5000` entradas, `> 500 MB` descomprimidos (`250 MB` em `file_analyzer`) e razão `> 100x` | `content_importer.py`, `file_analyzer.py`, `mod_manager.py` |
| 13 | **Conflitos de instalação** | `ModManager.detect_conflicts(game_id)` sinaliza sobreposição de caminhos entre mods | `mod_manager.py` |
| 14 | **Falha parcial no deploy (estado inconsistente)** | Rollback transacional atômico em `ModManager.enable_mod`: qualquer exceção restaura imediatamente todos os arquivos já copiados | `mod_manager.py` |
| 15 | **Execução acidental durante auditoria / anti-cheat** | `ContentImportInspector` é estritamente somente leitura; `SafetyGuard` bloqueia processos anti-cheat/competitivos; `MemoryResearchService` é somente leitura por padrão (`allow_write=False`) | `content_importer.py`, `safety.py`, `memory_research.py` |

## Riscos Residuais Conhecidos
- `OFFICIAL_EMBEDDED_PUBLIC_KEYS` inicia vazio (`{}`) até que uma infraestrutura oficial de release gere e embuta a chave pública offline de produção.
- A análise de binários é executada no mesmo processo Python em modo somente leitura (`pefile`); para arquivos de origem totalmente desconhecida em ambientes corporativos, recomenda-se sandbox de SO.
