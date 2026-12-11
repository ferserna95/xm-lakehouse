# Cómo contribuir

¡Gracias por tu interés en XM Lakehouse! Se aceptan contribuciones de cualquier tamaño: reportes de errores, mejoras de documentación, nuevas métricas del mercado eléctrico o pruebas.

> 🇬🇧 Contributions in English are welcome too.

## Preparar el entorno

```bash
git clone https://github.com/ferserna95/xm-lakehouse.git
cd xm-lakehouse
pip install -r requirements-dev.txt
make lint   # ruff
make test   # pytest; las pruebas de Spark se omiten si no hay pyspark
make fmt    # terraform fmt
```

No necesitas una cuenta de AWS para contribuir: el código, las pruebas y los modelos dbt (`dbt parse`) se validan localmente y en el CI de cada pull request.

## Por dónde empezar

- Issues con la etiqueta [`good first issue`](https://github.com/ferserna95/xm-lakehouse/labels/good%20first%20issue): tareas acotadas para una primera contribución.
- Issues con la etiqueta [`help wanted`](https://github.com/ferserna95/xm-lakehouse/labels/help%20wanted): piezas más grandes de los próximos pasos.
- Comenta en el issue antes de empezar, para no duplicar trabajo.

## Pautas

- **Una métrica o un tema por pull request**, con una descripción breve de qué cambia y por qué.
- **Valida contra XM.** Si agregas una métrica, compara al menos un valor contra las cifras oficiales publicadas por XM y deja la comparación en el PR.
- **Infraestructura en Terraform.** Ningún recurso se crea a mano; los cambios en `infra/` muestran su `terraform plan` en el PR.
- Pasa `make lint` y `make test` antes de abrir el PR.

## Reportar errores

Abre un issue con lo que ejecutaste, el resultado esperado frente al obtenido y, si aplica, la fecha o métrica de XM involucrada.
