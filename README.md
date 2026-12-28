# AD5X Universal

[English](README.en.md)

Escolha qual **Flashforge Adventurer 5X** vai imprimir no OrcaSlicer e em quais dos quatro slots estão seus filamentos. Use o mesmo perfil para máquinas com o firmware original da Flashforge ou com Brasa OS.

## Instalar no Windows, macOS ou Linux

Use o OrcaSlicer oficial **2.5.5 ou posterior**. Selecione o instalador para seu processador no Windows, o DMG universal no macOS ou o AppImage ou Flatpak no Linux. [Downloads do OrcaSlicer 2.5.5](https://github.com/OrcaSlicer/OrcaSlicer/releases/tag/v2.5.5)

1. Baixe **`ad5x_universal.py`** nos arquivos da release. O mesmo pacote inclui a aba Brasa e é usado nos três sistemas. [Releases do AD5X Universal](https://github.com/dmonteirosouza/ad5x-universal/releases/latest)
2. No OrcaSlicer, abra **Arquivo → Plugins**, clique na seta ao lado do botão de instalação e escolha **Instalar plugin local**. Selecione o `.py` baixado e marque **Ativar**. O Orca instala as dependências do plugin. [Guia de plugins locais do OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer/wiki/plugins_local)
3. Em **Preferências → Desenvolvedor → Recursos experimentais**, ative **Usar agentes de impressora em vez de hosts de impressão**. [Configure o perfil AD5X](docs/configuracao.md#configure-o-perfil)
4. Abra a aba **Brasa** com a impressora na mesma rede local. Use o cadastro manual para o firmware original da Flashforge ou se a descoberta estiver desativada. [Cadastre as impressoras](docs/configuracao.md#cadastre-as-impressoras)

A instalação e ativação da versão 0.2.6 foram verificadas no OrcaSlicer 2.5.5 para macOS. O envio físico pelo Windows e pelo Linux ainda está em validação.

## Atualizar no OrcaSlicer

Na aba **Brasa**, abra **Atualizações do AD5X Universal** e clique em **Verificar atualizações**. Depois da primeira consulta, a aba verifica novamente ao abrir em uma nova sessão do Orca.

1. Quando aparecer uma nova versão, clique em **Baixar pacote** e copie o caminho exibido.
2. Vá a **Arquivo → Plugins → Instalar plugin local**, selecione o arquivo `ad5x_universal.py` e confirme a substituição quando o Orca pedir. No Mac, use **⌘⇧G** no seletor para colar o caminho.
3. Marque **Ativar** na nova versão. O Orca pode pedir novamente as permissões do plugin.

Para quem instalou pela pasta manual, a aba Brasa orienta a remover a entrada antiga antes de instalar o pacote. O cadastro e o histórico ficam guardados fora da pasta substituída pelo Orca.

## Ver as impressoras e enviar uma impressão

A aba **Brasa** lista as impressoras por nome e reúne temperaturas, progresso e os quatro slots do IFS. Nas impressoras com Brasa OS, também mostra camada, ventoinha e tempos da impressão quando disponíveis. Para acompanhar uma impressora com câmera configurada, selecione-a e ligue **Ao vivo** no cartão **Câmera da câmara**. Se a descoberta estiver ativa e a impressora estiver na mesma rede, ela aparece pelo nome na aba e no seletor de envio.

![Aba Brasa no OrcaSlicer com o andamento, as etapas de impressão e os slots de filamento](docs/images/brasa-orca-pt.png)

*Captura com dados de demonstração.*

Use **Resumo** para acompanhar as etapas da impressão junto com a câmera e o IFS. Abra **Timelapses** para escolher pela miniatura, reproduzir, baixar ou remover os MP4 salvos na impressora selecionada.

Na primeira ativação, o Orca pode pedir acesso de rede para a descoberta e para o endereço da impressora.

Com o perfil Universal selecionado, fatie a placa e clique em **Imprimir placa**. Escolha a impressora pelo nome, confira os slots A1 a A4 e envie.

Para gravar, ligue **Timelapse** na janela de envio. No Brasa OS, a gravação por camada usa a câmera da impressora e a caixa de purga quando o plugin `brasa-timelapse` está habilitado. Ao desligar a opção, o Orca envia a impressão do Brasa sem gravação.

Para movimentar os eixos ou ajustar a impressora manualmente, use o painel físico do Brasa OS.

[Brasa OS](https://github.com/dmonteirosouza/brasa-os) · [API de agentes do OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer/wiki/printer_agent) · [Licença GPL-3.0](LICENSE)
