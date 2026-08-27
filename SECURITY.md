# Segurança

## Escopo

O projeto processa áudio local e se conecta por padrão somente a serviços loopback. O bind do Voice Processor Bridge é 127.0.0.1; Allow LAN exige opção explícita.

Não versione:

- .env ou settings.local.json;
- tokens, senhas, chaves ou credenciais;
- áudio ou transcripts do operador;
- logs, support bundles ou dumps;
- modelos, caches, builds ou executáveis.

Esta versão não implementa autenticação própria para exposição LAN do bridge. Se Allow LAN for usado, restrinja o acesso por rede e firewall e não exponha a porta à internet.

## Relato responsável

Reporte uma vulnerabilidade de forma privada ao mantenedor do repositório, com versão afetada, impacto e passos mínimos de reprodução. Não inclua dados pessoais, áudio ou credenciais no relato.

O projeto não anuncia programa de bug bounty.
