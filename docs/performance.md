# Desempenho

Os resultados dependem de CPU, driver, microfone, modelo STT e perfil. O repositório inclui scripts de benchmark, mas não publica áudio, modelos ou relatórios locais.

Metas de referência do perfil balanced:

- processamento DSP inferior à duração do frame;
- reação do VAD abaixo de 100 ms quando o ambiente permitir;
- endpointing configurado em torno de 400 ms;
- transporte loopback com baixa latência.

Esses valores são metas, não garantias. Execute scripts/benchmark_pipeline.py com fixture artificial própria para medir o host atual. Não versione a fixture, a gravação resultante nem o relatório de runtime.
