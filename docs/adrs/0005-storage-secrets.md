# ADR 0005: Objetos privados y secretos fuera de Git

- Estado: Accepted
- Fecha: 2026-07-02

## Contexto

XML, PDF y certificados son sensibles y no deben depender del filesystem de un
contenedor ni del historial Git.

## Decision

Usar MinIO privado para objetos versionados. PostgreSQL conserva metadatos y
hash. Certificados se protegen con envelope encryption; claves y contrasenas
viven en el gestor de secretos de infraestructura.

## Consecuencias

### Recuperación de la imagen existente (2026-12-08)

La publicación de IAERP encontró el retiro del artefacto público de MinIO en
Quay. Para este servidor se fija el digest ya inspeccionado en su caché y se usa
`pull_policy: never` en `compose.coolify.yaml`. Coolify conserva el papel de único
ejecutor desde CI y usa la misma imagen, volumen, credenciales y configuración de
almacenamiento. Esta medida permite publicar la corrección bancaria sin migrar los
objetos ni cambiar la versión del servidor S3.

La caché exacta es un requisito de este despliegue. Una instalación en otro nodo o
una restauración necesita provisionar primero ese artefacto verificado desde una
copia propia confiable; no puede depender de descargarlo de Quay. La pérdida de
esa caché puede impedir el arranque. La custodia de una imagen reproducible en un
registro propio y la evolución del almacenamiento requieren un trabajo separado.
El [procedimiento operativo](../10-operations.md#artefacto-minio-existente-en-coolify)
registra la identidad y la comprobación previa.

- Se requieren backup y monitoreo de MinIO.
- Descargas son autorizadas y temporales.
- Certificados heredados deben recargarse o trasladarse de forma cifrada.
