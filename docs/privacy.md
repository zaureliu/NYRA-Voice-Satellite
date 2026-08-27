# Privacidade

O NYRA Voice Satellite foi projetado para processamento local.

- áudio bruto não é salvo por padrão;
- persistência e logging de transcripts ficam desligados por padrão;
- modelos STT/VAD permanecem no host e não são versionados;
- settings.local.json contém escolhas da máquina e fica fora do Git;
- logs, caches, support bundles e diagnósticos são dados locais;
- a conexão padrão com NYRA e Voice Processor Bridge usa 127.0.0.1;
- Allow LAN é opt-in e não deve ser habilitado sem avaliar a rede e o firewall.

Antes de compartilhar um support bundle, confirme que ele não contém contexto que você considere privado. Nunca publique gravações, transcripts, identificadores de dispositivos ou configurações locais.
