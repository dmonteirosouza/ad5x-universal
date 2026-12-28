# Configurar o AD5X Universal

[English](setup.en.md)

## Cadastre as impressoras

O Brasa com descoberta ativa aparece automaticamente na mesma rede local. Para cadastrar uma impressora manualmente, ative o plugin, abra a aba **Brasa** e vá a **Ajuda → Mostrar pasta de configuração** no OrcaSlicer. Copie [`printers.example.json`](../printers.example.json) para `orca_plugins/.ad5x-universal/printers.json` dentro dessa pasta. Se `printers.json` já existir, edite o seu cadastro. [Como abrir a pasta de configuração](https://github.com/OrcaSlicer/OrcaSlicer/wiki/how_to_create_profiles)

Abra `printers.json` como texto puro, mantenha as aspas e vírgulas e troque o nome e o endereço IP pelos que aparecem no painel da máquina.

- **Firmware original da Flashforge.** Use `flashforge` no campo `firmware` e preencha o número de série e o código de acesso LAN.
- **Brasa OS ou Kiln OS.** Use `moonraker` no campo `firmware`. O exemplo dessa impressora tem apenas nome, tipo e endereço.

Guarde `printers.json` no computador, pois ele pode conter códigos de acesso.

Depois de editar, desative e reative o plugin em **Arquivo → Plugins** para carregar os endereços novos. O cadastro fica nessa pasta quando você instala uma nova versão. A opção **Mostrar pasta de configuração** também abre o local correto em instalações portáteis ou Flatpak.

## Configure o perfil

Faça isso uma vez para o perfil que você vai usar com o plugin.

1. Duplique o perfil de fábrica **Flashforge AD5X 0.4 nozzle** no OrcaSlicer.
2. Abra as configurações do perfil duplicado e selecione **AD5X Universal** como agente de impressora.
3. Nos campos de **G-code da máquina**, cole as linhas abaixo nos campos correspondentes.

| Campo | Cole este texto |
| --- | --- |
| Início da máquina | `AD5X_START BED=[bed_temperature_initial_layer_single] EXTRUDER=[nozzle_temperature_initial_layer] TOOL=[initial_tool]` |
| Fim da máquina | `AD5X_END` |
| Troca de filamento | `T[next_extruder]` |
| Pausa | `AD5X_PAUSE` |

Salve o perfil e fatie a placa novamente. O plugin traduz esses comandos na hora de enviar. Arquivos que contêm essas linhas precisam passar pelo plugin antes de serem impressos.

Na Flashforge original, envie uma placa por vez. O plugin conserva o 3MF
fatiado, com a miniatura e as informações da peça. No Brasa OS, ele envia o
G-code da placa selecionada.

Se o Orca pedir permissão, confira se o pedido é para os endereços das suas impressoras ou para a pasta temporária de modelos do Orca.

## Quando duas cores compartilham um slot

O seletor do Orca é para associar cada filamento do projeto a um slot. O
plugin interrompe o envio se dois filamentos estiverem associados ao mesmo
slot. A impressora precisa de uma pausa explícita para dar tempo de trocar
a bobina.

Quando a primeira cor termina antes de a segunda começar, use o mesmo
filamento no fatiador para as duas partes. Fatie e, na prévia, adicione uma
pausa na camada em que a segunda cor começa. Na hora de enviar, selecione o
slot dessa bobina uma única vez. Confira se a pausa ficou antes da parte da
segunda cor. A troca física no Brasa OS ainda está em validação.
