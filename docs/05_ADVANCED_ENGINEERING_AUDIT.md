# Auditoria Técnica Avançada — VORTEX

Data: 2026-12-21  
Escopo: Diagnóstico direto do código-fonte existente do **VORTEX** antes da evolução para arquitetura extensível de adaptadores, criptografia de produção, endurecimento de segurança e validação em jogos reais.

---

## 1. Diagnóstico Real dos Módulos Inspecionados

### 1.1. `src/vortex/core/crypto.py` e `src/vortex/services/package_validator.py` (Prioridade Crítica)
- **Achado crítico (elevação de confiança):** em `package_validator.py` (linhas 230–232), qualquer assinatura Ed25519 válida contra qualquer chave presente em `trusted_keys` recebia `trust_level = "official_signed"`, mesmo sendo uma chave local gerada pelo próprio usuário (`origin="local_studio"`).
- **Achado criptográfico:** `crypto.py` implementava aritmética Ed25519 em Python puro (não tempo-constante; sem auditoria externa). Substituir pela biblioteca consolidada **`cryptography`** (backend OpenSSL, RFC 8032 interoperável).
- **Achados de ciclo de vida de chaves:** ausência de suporte a **revogação** (`revoked`, `revoked_reason`), **rotação** de chave local, rejeição explícita de algoritmos incompatíveis e separação estrutural entre chaves públicas oficiais embutidas (somente leitura) e chaves locais do usuário.

### 1.2. `src/vortex/studio/game_analyzer.py` (Prioridade Alta)
- **Arquitetura monolítica:** detecção de engine e frameworks em uma única função, sem contrato de adaptadores plugáveis (`engines/` e `games/`).
- **Lacuna de arquitetura PE:** reconhecia `x64` (`0x8664`) e `x86` (`0x014C`), mas não `ARM64` (`0xAA64`).
- **Limite de hash insuficiente:** `max_hash_mb = 250` fazia `ACOdyssey.exe` (`286.453.072 bytes`, ~273 MB) ficar **sem hash SHA-256** no relatório técnico. Elevar o limite padrão para `512 MB`.
- **Falso positivo parcial em `imports`:** binários protegidos/empacotados (`RDR2.exe` com entropia `.text = 7.997`, `ACOdyssey.exe` com `.pdata = 7.94` e versão PE vazia) exibem `packed_hint=True` e poucas DLLs importadas diretamente — o relatório deve sinalizar isso honestamente sem tentar unpacking/bypass.

### 1.3. `src/vortex/studio/file_analyzer.py` (Prioridade Alta)
- Identificação de formatos proprietários baseada apenas em extensão e magic simples; faltam parsers de cabeçalho para `UnityFS`/`UnityWeb`, `.pak`, `RPF7`/`RPF8`, `.forge` (`scimitar`) e `GDPC`.
- Ausência de tabela persistente de histórico de extrações (`extraction_records`) registrando hash original, hash de saída, ferramenta, licença, origem e limitações.
- Faltam limites explícitos de segurança na extração ZIP (tamanho máximo, razão de expansão anti zip-bomb, bloqueio de symlinks e barras invertidas `\` no zip-slip).

### 1.4. `src/vortex/studio/memory_research.py` (Prioridade Alta)
- Faltava o estado **`observed`** entre `candidate` e `verified` (impedindo separar leitura passiva de prova de escrita).
- `validate_discovery(...)` realizava escrita de sonda diretamente por padrão; deve operar em modo **somente leitura por padrão** e exigir `allow_write=True` explícito para prova *write-verify-restore*.
- Faltavam agrupamento por categoria/estado (`group_discoveries`), histórico acumulativo de validação (`validation_history`) e revalidação explícita de descobertas `stale`.

### 1.5. `src/vortex/studio/mod_generator.py` e `src/vortex/services/mod_manager.py` (Prioridade Alta)
- `mod_generator.py` não suportava **XML** (necessário para arquivos reais como `Red Dead Redemption 2/Settings/system.xml`), nem pastas de configuração externas ao `install_dir` (como `Documents\Rockstar Games\...` e `Documents\Assassin's Creed Odyssey`).
- Manifesto carecia de `install_steps`, `remove_steps`, `rollback_procedure`, `compatibility` detalhado e hash original + modificado.
- `mod_manager.py` não fazia **rollback transacional atômico** se uma cópia falhasse no meio do `enable_mod`, nem verificava symlinks/zip-bomb/backslash traversal em `add_mod`.

### 1.6. `src/vortex/studio/content_importer.py` (Prioridade Crítica)
- Faltavam limites de tamanho (`MAX_JSON_BYTES`, `MAX_ZIP_BYTES`, `MAX_ZIP_UNCOMPRESSED`, `MAX_ZIP_RATIO`, `MAX_ZIP_ENTRIES`), detecção de symlinks em ZIP e verificação de traversal com barra invertida (`\`) ou elevação de confiança via metadados JSON.

### 1.7. `src/vortex/studio/trainer_generator.py` (Prioridade Média-Alta)
- Necessário registrar explicitamente por opção: `source_discovery_id`, `initial_state`, `validation_rules`, `deactivation_behavior`, além de `engine_type`, `build_version` e `build_hash` no pacote.
- Garantir que `candidate`, `observed`, `stale` e `rejected` sejam **sempre recusados**.

---

## 2. Prioridades de Implementação

1. **P0 — Criptografia & Confiança:** migrar para `cryptography` Ed25519, separar chaves oficiais vs locais (`official_signed` vs `local_signed`), revogação e rotação.
2. **P0 — Hardening de Importação & Deploy:** limites anti zip-bomb, bloqueio de symlinks/zip-slip Windows+POSIX e rollback transacional no `ModManager`.
3. **P1 — Adaptadores Plugáveis:** criar `studio/engines/` (7 adaptadores) e `studio/games/` (`RDR2Adapter`, `ACOdysseyAdapter`), mais `ARM64` e hash até 512 MB.
4. **P1 — Pesquisa & Geração Avançada:** estado `observed`, escrita opt-in, patch XML + configs externas, `extraction_records` (22ª tabela SQLite).
5. **P1 — Validação Real:** analisar `RDR2` e `ACOdyssey` somente leitura e validar patches XML/INI reais em cópias isoladas de `system.xml` e `ACOdyssey.ini` com rollback byte-a-byte.
6. **P2 — UI Studio & Documentação Final:** barra de progresso/estágio, controles de revogação/rotação, observação passiva e relatórios `06_REAL_WORLD_VALIDATION.md` e `07_SECURITY_AUDIT.md`.
