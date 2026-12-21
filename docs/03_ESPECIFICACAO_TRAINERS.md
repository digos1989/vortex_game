# Especificação Técnica de Pacotes de Trainer — VORTEX (`vortex-trainer-pkg-v2`)

Este documento define o formato aberto, declarativo e versionado utilizado pelo **VORTEX** para distribuir trainers e conjuntos de opções de forma segura, auditável e 100% compatível com operação offline.

## 1. Princípios de Segurança

- **Declarativo apenas:** pacotes v2 **não** podem conter código executável arbitrário, scripts, shellcode, DLLs ou instruções de injeção.
- **Chaves proibidas (rejeição automática):** `exec`, `script`, `code`, `eval`, `dll`, `shellcode`, `auto_inject`, `payload_b64`, `command`, `subprocess` em qualquer nível do JSON.
- **Integridade obrigatória:** todo pacote deve declarar `integrity_sha256` calculado sobre o JSON canônico (chaves ordenadas, sem espaços extras, UTF-8, excluindo `integrity_sha256`, `signature`, `trust_level`, `source_id`).
- **Compatibilidade honesta:** nunca use `compatible_versions: ["*"]` para jogos comerciais; registre versões PE exatas (`file_version` / `product_version`) e/ou hashes SHA-256 reais do executável testado.

## 2. Estrutura do Pacote JSON

```json
{
  "id": "exemplo_story_pack",
  "schema_version": "2.0",
  "game_title": "Exemplo Single-Player",
  "game_match": {
    "steam_appid": "123456",
    "epic_id": "",
    "gog_id": "",
    "ubisoft_id": "",
    "exe_names": ["ExemploGame.exe"],
    "title_aliases": ["Exemplo SP"]
  },
  "name": "Exemplo — Story Pack",
  "creator": "Sua Equipe",
  "trainer_version": "1.0.0",
  "updated_at": "2026-12-21",
  "platforms": ["Steam", "GOG", "Epic"],
  "compatible_versions": ["1.4.2.0"],
  "compatible_hashes": ["<sha256-minusculo-do-exe>"],
  "requirements": ["Apenas modo single-player offline"],
  "startup_notes": "Notas de inicialização exibidas no Histórico.",
  "shutdown_notes": "Valores originais são restaurados ao desativar/desconectar.",
  "changelog": [
    {
      "version": "1.0.0",
      "date": "2026-12-21",
      "notes": "Publicação inicial validada."
    }
  ],
  "options": [
    {
      "id": "opt_health",
      "name": "Vida Infinita",
      "description": "Mantém a vida do jogador cheia.",
      "category": "Player",
      "playstyle": "assist",
      "control_type": "toggle",
      "value_type": "float",
      "address_expr": "0x0",
      "target_value": "100",
      "min_value": 0,
      "max_value": 1000,
      "step": 1,
      "hotkey": "Num1",
      "pinned": true
    }
  ],
  "deprecated": false,
  "deprecation_reason": "",
  "integrity_sha256": "<sha256-canonico-do-pacote>"
}
```

## 3. Tipos de Controle Dinâmicos Suportados

| `control_type` | Componente gerado na UI | Uso recomendado |
|---|---|---|
| `toggle` | Switch `Off/On` + badge de hotkey | Opções de congelar/manter valor |
| `numeric` | Slider + `QDoubleSpinBox` | Valores exatos (energia, munição, RAM) |
| `multiplier` | Slider + spinbox com sufixo `x` | Multiplicadores (XP, moedas, velocidade) |
| `quantity` | Slider + spinbox inteiro/float | Quantidade de itens ou moeda |
| `choice` | Seletor `QComboBox` (requer `choices`) | Presets discretos (`[{"label": "...", "value": "..."}]`) |
| `action` | Botão de ação única | Recargas ou escritas pontuais |

Tipos de valor (`value_type`): `int8`, `int16`, `int32`, `int64`, `float`, `double`, `bytes`.  
Estilos de jogo (`playstyle`): `assist`, `easier`, `sandbox`.  
Categorias padrão: `Player`, `Inventory`, `Stats`, `Vehicles`, `Teleport`.

## 4. Cálculo de `integrity_sha256`

```python
from vortex.services.package_validator import compute_package_sha256, validate_package

raw["integrity_sha256"] = compute_package_sha256(raw)
ok, pkg, errors = validate_package(raw, source_id="creator_import", require_hash=True)
assert ok, errors
```

## 5. Estados de Compatibilidade

O `CompatibilityEngine` avalia cada instalação local de forma honesta:

1. `compatible` — hash SHA-256 do executável **ou** versão PE corresponde exatamente ao build testado (`allow_execution = True`).
2. `unconfirmed` — sem evidência suficiente de versão/hash (`allow_execution = False`).
3. `update_available` — versão instalada do trainer é anterior à última versão no catálogo (`allow_execution = False`).
4. `outdated` — jogo atualizado além da versão testada ou hash divergente (`allow_execution = False`).
5. `incompatible` — conflito claro de versão principal, plataforma ou integridade rejeitada (`allow_execution = False`).
6. `under_review` — pacote marcado como `deprecated: true` (`allow_execution = False`).

## 6. Fluxo de Publicação em Catálogo

1. Valide o pacote com `validate_package(..., require_hash=True)`.
2. Inclua o objeto no array `"trainers"` de um arquivo de catálogo JSON (`{"catalog_version": "2.0.0", "trainers": [...]}`).
3. Importe localmente em **Ferramentas Avançadas / Criadores → Importar Pacote de Criador (.json)** ou adicione o arquivo/URL HTTPS em **Configurações → Motor e Pastas → Fontes do Catálogo e Sincronização**.
4. O VORTEX preserva compatibilidade total offline e nunca executa código externo durante a sincronização.
