# AD5X Universal

[English](README.en.md)

Escolha qual **Flashforge Adventurer 5X** vai imprimir no OrcaSlicer e em quais dos quatro slots estão seus filamentos. Use o mesmo perfil para máquinas com o firmware original da Flashforge ou com Brasa OS.

## Instalar no Mac

1. [Baixe o ZIP do plugin](https://github.com/dmonteirosouza/ad5x-universal/archive/refs/heads/main.zip) e abra-o.
2. Feche o OrcaSlicer. No Finder, abra **Ir → Ir para a pasta** e digite `~/Library/Application Support/OrcaSlicer/orca_plugins`. Se a pasta ainda não existir, crie `orca_plugins` dentro da pasta do OrcaSlicer.
3. Dentro de `orca_plugins`, crie uma pasta chamada `ad5x_universal` e coloque `ad5x_universal.py` e `brasa.html` nela.
4. Para impressoras com firmware original ou cadastro manual, copie também `printers.example.json`, renomeie para `printers.json` e preencha os dados da sua máquina. [Veja o que preencher](docs/configuracao.md#cadastre-as-impressoras)
5. Abra o OrcaSlicer, ative **Usar agentes de impressora em vez de hosts de impressão** nas preferências e confira se **AD5X Universal** aparece habilitado nos plugins. [Configure seu perfil uma vez](docs/configuracao.md#configure-o-perfil)

## Ver as impressoras e enviar uma impressão

A aba **Brasa** lista as impressoras por nome e mostra as temperaturas, o progresso e os quatro slots do IFS. Nas impressoras com Brasa OS, também mostra tempo decorrido, camada e ventilação da peça quando esses dados estão disponíveis. Se a descoberta estiver ativa e a impressora estiver na mesma rede, ela aparece com seu nome na aba e no seletor de envio. O botão **Abrir Fluidd** dá acesso ao painel web completo.

Na primeira ativação, o Orca pode pedir acesso de rede para a descoberta e para o endereço da impressora.

Com o perfil Universal selecionado, fatie a placa e clique em **Imprimir placa**. Escolha a impressora pelo nome, confira os slots A1 a A4 e envie.

O plugin foi testado no **OrcaSlicer 2.5.3 para macOS**. Para movimento, câmera ou controle manual da impressora, use o painel dela ou o Fluidd.

[Brasa OS](https://github.com/dmonteirosouza/brasa-os) · [API de agentes do OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer/wiki/printer_agent) · [Licença GPL-3.0](LICENSE)
