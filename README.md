# AD5X Universal

[Read in English](README.en.md)

Plugin de conexão para o **OrcaSlicer oficial**. Use um perfil da Flashforge Adventurer 5X para fatiar, escolha a impressora pelo nome na janela de envio e associe os filamentos aos quatro canais do IFS daquele destino.

O plugin funciona com o firmware original da Flashforge e com instalações Brasa OS ou Kiln OS que exponham o Moonraker e o IFS na rede local. A versão 0.1.1 foi validada com o OrcaSlicer 2.5.3 no macOS.

## Instalação

1. No OrcaSlicer, ative os agentes de impressora e abra a pasta de dados do aplicativo. No macOS, ela fica em `~/Library/Application Support/OrcaSlicer`.
2. Com o Orca fechado, coloque [ad5x_universal.py](ad5x_universal.py) em `orca_plugins/ad5x_universal/` dentro dessa pasta.
3. Copie [printers.example.json](printers.example.json) como `printers.json` ao lado do script. Preencha o nome e o IPv4 de cada máquina. Para `flashforge`, preencha também o número de série e o código de acesso LAN. Para `moonraker`, o plugin usa o acesso local por HTTP.
4. Abra o Orca e confira se o **AD5X Universal** está habilitado na lista de plugins. Permita a rede apenas para os destinos cadastrados. Para enviar placas, conceda leitura da pasta temporária de modelos indicada pelo Orca.

Guarde `printers.json` no seu computador. Ele contém o cadastro e pode conter códigos de acesso.

## Perfil no Orca

Duplique o perfil de fábrica **Flashforge AD5X 0.4 nozzle**, selecione o agente **AD5X Universal** e aplique estes trechos nos campos correspondentes de G-code da máquina.

| Campo | Conteúdo |
| --- | --- |
| Início | `AD5X_START BED=[bed_temperature_initial_layer_single] EXTRUDER=[nozzle_temperature_initial_layer] TOOL=[initial_tool]` |
| Fim | `AD5X_END` |
| Troca de filamento | `T[next_extruder]` |

Fatie novamente depois de aplicar o perfil. Em **Imprimir placa**, escolha o destino, confira os slots A1–A4 e selecione o nivelamento conforme necessário. O agente converte os marcadores para o firmware escolhido durante o envio. Arquivos com esses marcadores precisam passar pelo plugin antes de serem usados na impressora.

O Orca controla a aparência dos campos na janela de envio. Para câmera, movimento, aquecimento e operações manuais, use o painel da impressora ou o Fluidd.

## Desenvolvimento

Execute os testes de conversão e de protocolo com Python 3.12 ou superior.

```sh
python3 -m unittest -v test_agent
```

[Brasa OS](https://github.com/dmonteirosouza/brasa-os) · [API de agentes do OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer/wiki/printer_agent) · [Licença GPL-3.0](LICENSE)
