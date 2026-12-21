# Validação em Cenários Reais — VORTEX

Data: 2026-12-21  
Escopo: Evidências reais coletadas em modo **somente leitura** sobre os jogos Steam instalados localmente e em **cópias isoladas** de arquivos reais de configuração, além da validação ao vivo em subprocesso de laboratório.

---

## 1. Jogos Comerciais Analisados (Somente Leitura)

### 1.1. Red Dead Redemption 2 — Steam AppID `1174180`
- **Executável:** `F:\SteamLibrary\steamapps\common\Red Dead Redemption 2\RDR2.exe` (`89.562.608 bytes`)
- **Versão PE:** `1.0.1491.50`
- **Arquitetura / Subsystem:** `x64` / `GUI`
- **Data de compilação PE:** `2024-03-11`
- **SHA-256 real:** `b56c9548f670654a9b73bf25def3cd73af12e269f6e47dba28a34079adaf465e`
- **Entropia de seções:** `.text = 7.997` (`packed_hint = True`)
- **Engine / Adaptador:** `rage (RPF)` / `rdr2_rage`
- **Arquivos encontrados:** contêineres `.rpf` (`anim_0.rpf`, `appdata0_update.rpf`, `common_0.rpf`, `data_0.rpf`, `hd_0.rpf`), `system.xml` em `Documents\Rockstar Games\Red Dead Redemption 2\Settings\system.xml`.
- **Estado de compatibilidade de trainer de memória:** **`unconfirmed`** (`allow_execution = False`). Nenhum endereço fictício cadastrado.

#### Validação Real de Mod de Configuração (`rdr2_disable_motion_blur` em cópia isolada de `system.xml`)
- **Override aplicado:** `advancedGraphics/motionBlur@value = "false"`
- **SHA-256 original:** `0e802848444ce760...`
- **SHA-256 após `ModManager.enable_mod`:** `20288cec932421be...`
- **SHA-256 após `ModManager.disable_mod`:** `0e802848444ce760...` (**restauração byte-a-byte exata!**)
- **Nota:** o arquivo original em `Documents\` **não foi alterado**.

### 1.2. Assassin's Creed Odyssey — Steam AppID `812140`
- **Executável:** `F:\SteamLibrary\steamapps\common\Assassins Creed Odyssey\ACOdyssey.exe` (`286.453.072 bytes`)
- **Versão PE:** *(vazia nos recursos do binário)*
- **Arquitetura / Subsystem:** `x64` / `GUI`
- **Data de compilação PE:** `2021-11-19`
- **SHA-256 real:** `ac327dad2cbbdd72a3fda8e99cbeab9d12af328363e4f09bc5674bdd36b8c483`
- **Entropia de seções:** `.pdata = 7.94`, `.text1 = 7.309` (`packed_hint = True`)
- **Engine / Adaptador:** `anvil (AnvilNext)` / `ac_odyssey_anvil`
- **Arquivos encontrados:** layout modular `dlc_14`…`dlc_28`, `streaminginstall.ini`, `ACOdyssey.ini` em `Documents\Assassin's Creed Odyssey\ACOdyssey.ini`.
- **Estado de compatibilidade de trainer de memória:** **`unconfirmed`** (`allow_execution = False`).

#### Validação Real de Mod de Configuração (`aco_clean_image` em cópia isolada de `ACOdyssey.ini`)
- **Overrides aplicados:** `Graphics.Bloom = "0"`, `Graphics.DOF = "0"`
- **SHA-256 original:** `eea7d4bc0998edcd...`
- **SHA-256 após `ModManager.enable_mod`:** `ae87b846b6b6d295...`
- **SHA-256 após `ModManager.disable_mod`:** `eea7d4bc0998edcd...` (**restauração byte-a-byte exata!**)
- **Nota:** o arquivo original em `Documents\` **não foi alterado**.

---

## 2. Validação de Laboratório (Não Comercial)

- **Alvo:** `tests/test_target_dummy.py` (subprocesso isolado com memória real x64)
- **Fluxo completo validado:**
  1. Registro de descoberta `candidate` → `TrainerGenerator` **recusou** gerar pacote.
  2. `observe_discovery` (somente leitura) → estado `observed` → `TrainerGenerator` **recusou** gerar pacote.
  3. `validate_discovery(..., allow_write=True)` → leitura `100` → gravação `101` → releitura `101` → restauração `100` → estado `verified`.
  4. `TrainerGenerator` gerou pacote `vortex-trainer-pkg-v2` com SHA-256 + assinatura **Ed25519 local** (`trust_level = local_signed`, nunca `official_signed`).
  5. Instalação no `CatalogManager`, ativação pelo `TrainerRuntimeController` (**valor real `999`** no processo), desativação (**valor real restaurado para `100`**).
  6. Alteração simulada de build invalidou automaticamente a descoberta para **`stale`**.

---

## 3. Avaliação Honesta de Limitações

- **Mods de configuração (XML/INI/JSON):** **100% validados** em cópias reais de `system.xml` e `ACOdyssey.ini` com rollback byte-a-byte.
- **Trainers de memória para RDR2 / ACO:** **NÃO validados** neste ambiente. Ambos os binários exibem alta entropia (`packed_hint = True`) e exigiriam engenharia reversa específica em sessão single-player autorizada sem anti-cheat. O VORTEX mantém ambos honestamente como **`unconfirmed`**.
- **Contêineres proprietários (`.rpf`, `.forge`, `.pak`):** catalogação de cabeçalhos/metadados apenas, sem bypass de DRM ou extração proprietária.
