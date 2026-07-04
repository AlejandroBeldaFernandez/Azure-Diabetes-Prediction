# Diabetes Predictor Serverless en Azure

Mini proyecto de aprendizaje de cloud computing en Microsoft Azure: despliegue end-to-end de
un modelo de regresion mediante Blob Storage y Azure Functions. El caso de uso (prediccion
sobre el dataset de diabetes de scikit-learn) es deliberadamente simple; el objetivo no es el
modelo, sino demostrar el manejo practico de una arquitectura serverless en Azure.

*(English version: [README.md](README.md))*

Existe un proyecto equivalente en AWS (S3 + Lambda + API Gateway) dentro de este mismo
portfolio. Las dos diferencias principales frente a esa version se comentan en la seccion de
arquitectura y en la de reproduccion: Azure no necesita un servicio adicional tipo API Gateway
para exponer el endpoint, y el borrado de recursos es mas limpio gracias al grupo de recursos.

## Arquitectura

```
Cliente (curl)
      |
      | POST /api/predict (JSON: {"features": [...]})
      v
Azure Functions (HTTP trigger) -- diabetes-predictor
      |
      | descarga el modelo (primera invocacion, luego cache en memoria)
      v
Azure Blob Storage -- Storage Account: diabetesmodelo
      Contenedor: modelos
      Blob: pipeline_diabetes.pkl
```

El flujo es el siguiente:

1. El modelo entrenado (`pipeline_diabetes.pkl`) se sube a un contenedor de Blob Storage,
   separado por completo del codigo de la funcion.
2. Un cliente envia una peticion HTTP POST con las 10 features del dataset a `/api/predict`.
3. Azure Functions recibe la peticion mediante su trigger HTTP. En la primera invocacion,
   descarga el blob del modelo y lo carga en memoria; en invocaciones posteriores reutiliza
   esa copia en cache, evitando descargas repetidas.
4. La funcion ejecuta la prediccion con el pipeline y devuelve el resultado en JSON.

**Diferencia clave con el proyecto de AWS**: en AWS es necesario anadir API Gateway como capa
independiente para exponer la Lambda publicamente. En Azure, el propio trigger HTTP de
Functions ya actua como puerta de entrada publica: una pieza menos que montar y mantener.

## Servicios usados y por que

- **Azure Blob Storage**: almacena el modelo serializado (`pipeline_diabetes.pkl`, 425 KB).
  Permite separar el modelo del codigo de la funcion, de forma que el modelo se pueda
  actualizar sin redesplegar la funcion. Es el equivalente directo a S3 en AWS.

- **Azure Functions** (plan de consumo, Linux, Python 3.11): ejecuta el codigo de inferencia
  de forma serverless. Solo se consume recursos cuando se ejecuta una peticion; no hay
  servidor permanente en ejecucion. Es el equivalente a Lambda en AWS, con la ventaja de que
  el trigger HTTP ya expone una URL publica sin necesidad de un servicio adicional.

- **Grupo de recursos** (`diabetes-serverless`): contenedor logico que agrupa todos los
  recursos del proyecto. Ventaja operacional frente a AWS: borrar el grupo de recursos
  elimina de una sola vez todo lo asociado al proyecto, sin tener que borrar cada servicio
  por separado.

Servicios deliberadamente **no** usados:

- **Azure Machine Learning**: equivalente a SageMaker en AWS. Es una plataforma pensada para
  ciclos de vida de ML mas completos (entrenamiento distribuido, registro de experimentos,
  MLOps); resulta excesiva e innecesaria para un proyecto de aprendizaje de esta escala.
- **API Gateway**: no existe como servicio separado necesario en este caso, porque el trigger
  HTTP de Azure Functions cumple esa funcion de forma nativa.

## Modelo y datos

El modelo es intencionadamente simple porque el foco del proyecto es la infraestructura de
despliegue, no el rendimiento predictivo.

- Dataset: `diabetes` de scikit-learn (`load_diabetes`), 442 muestras, 10 features numericas,
  variable objetivo continua (medida de progresion de la enfermedad al cabo de un ano).
- Split: `train_test_split` con `test_size=0.2` y `random_state=123`.
- Pipeline: `StandardScaler` + `RandomForestRegressor` (`random_state=123`, `max_depth=5`,
  `n_estimators=100`). El escalado tiene mas justificacion aqui que en un caso como Iris,
  ya que las features de este dataset tienen escalas muy distintas entre si. Se opto por
  RandomForest en lugar de un arbol simple para mejorar las metricas de partida.
- Evaluacion: **RMSE 54.01**, **R2 0.537**. Es un resultado razonable para este dataset, que
  tiene un techo natural de rendimiento limitado por su alta varianza inherente.
- Serializacion con `joblib` como `pipeline_diabetes.pkl` (425 KB).

Nota tecnica: a diferencia del proyecto equivalente en AWS (donde se uso `load_iris` con
`as_frame=True`, introduciendo una dependencia de pandas en la deserializacion del pipeline),
aqui se uso `load_diabetes()` sin `as_frame`, que devuelve arrays de numpy directamente. Esto
evita la dependencia de pandas en el handler y reduce el tamano de las dependencias
desplegadas.

## Fricciones reales

Esta seccion documenta los problemas concretos que surgieron durante el despliegue y como se
resolvieron. Se incluyen porque forman parte real del aprendizaje del proyecto.

1. **Creacion de cuenta**: se dio de alta una cuenta Azure Free Account (200 USD de credito
   durante 30 dias, con spending limit activado por defecto) y se configuro una alerta de
   presupuesto de 5 USD en Cost Management antes de crear ningun recurso.

2. **Plan de consumo no compatible con la suscripcion gratuita**. El primer intento de crear
   la Function App se hizo desde el portal web y fallo por dos motivos:
   - El plan "Consumo flexible" (Flex Consumption), que Azure recomienda por defecto para
     Python, no es compatible con la suscripcion de prueba gratuita.
   - El plan "Consumo (Windows)" no permitia seleccionar Python como runtime desde la
     interfaz web.

   La solucion fue crear la Function App directamente mediante Azure CLI, que si permite
   especificar runtime y plan de forma explicita:

   ```bash
   az functionapp create \
     --resource-group diabetes-serverless \
     --consumption-plan-location northeurope \
     --runtime python \
     --runtime-version 3.11 \
     --functions-version 4 \
     --name diabetes-predictor \
     --storage-account diabetesmodelo \
     --os-type linux
   ```

3. **Restricciones de region**. Al crear la Function App por CLI, tanto Spain Central como
   West Europe fallaron:
   - Spain Central: `Requested features are not supported in region`.
   - West Europe: `The selected region is currently not accepting new customers`.
   - North Europe funciono sin problemas.

   Esto obligo a separar la region del grupo de recursos y de la Storage Account (Spain
   Central) de la region final de la Function App (North Europe), algo a tener en cuenta al
   planificar despliegues reales donde la latencia entre servicios importa.

4. **Proveedor de recursos no registrado**. La suscripcion no tenia registrado el proveedor
   `Microsoft.Web`, necesario para crear Function Apps por CLI. Se resolvio con:

   ```bash
   az provider register --namespace Microsoft.Web
   ```

5. **Permisos de npm al instalar Azure Functions Core Tools**. La instalacion global con
   `npm install -g azure-functions-core-tools@4 --unsafe-perm true` fallo con un error
   `EACCES` de permisos. Se resolvio configurando un directorio npm global dentro de la
   carpeta de usuario (`~/.npm-global`) y anadiendolo al `PATH` en la configuracion de fish
   shell (`~/.config/fish/config.fish`), evitando asi el uso de `sudo` para paquetes globales
   de Node.

6. **Aviso de version de Python durante el despliegue**. La CLI advirtio de una diferencia
   entre la version local (3.12) y la version del entorno de Azure (3.11). Era un aviso
   informativo, no bloqueante, y el despliegue se completo sin problemas.

7. **Mensaje de estado de despliegue enganoso**. Tras ejecutar
   `func azure functionapp publish diabetes-predictor`, la CLI mostro el mensaje
   `Failed to retrieve remote build status`, dando la impresion de un fallo. En realidad la
   CLI habia perdido el seguimiento del progreso del build remoto, pero el despliegue se
   completo correctamente en segundo plano, confirmado despues con una llamada real al
   endpoint:

   ```bash
   az functionapp show --name diabetes-predictor --resource-group diabetes-serverless --query "state"
   "Running"
   ```

## Resultado

Verificacion end-to-end con una llamada real desde terminal local:

```bash
curl -X POST "https://diabetes-predictor.azurewebsites.net/api/predict" \
  -H "Content-Type: application/json" \
  -d '{"features": [0.038, 0.050, 0.061, 0.021, -0.044, -0.034, -0.043, -0.002, 0.019, -0.017]}'
```

Respuesta:

```json
{"prediction": 188.19, "note": "Predicted disease progression score (continuous value)"}
```

### Capturas

![Contenedor de Blob Storage con el modelo subido](screenshots/01-blob-storage.png)
*El contenedor `modelos` en la Storage Account `diabetesmodelo`, con `pipeline_diabetes.pkl` subido.*

![Grupo de recursos, alerta de presupuesto y contenedor creados](screenshots/02-resource-group-created.png)
*Notificaciones del portal de Azure confirmando la creacion del grupo de recursos, la alerta de presupuesto y el contenedor de almacenamiento.*

## Como reproducirlo

Guia de alto nivel, pensada para alguien que ya tiene conocimientos previos de Azure. El paso
menos obvio, y el que motivo mas fricciones, es la creacion de la Function App: hacerlo por
CLI en lugar de por el portal web.

1. Entrenar el modelo y generar el artefacto:

   ```bash
   python train.py
   ```

2. Crear el grupo de recursos y la Storage Account, y subir el modelo al contenedor:

   ```bash
   az group create --name diabetes-serverless --location spaincentral

   az storage account create \
     --name diabetesmodelo \
     --resource-group diabetes-serverless \
     --location spaincentral \
     --sku Standard_LRS

   az storage container create --name modelos --account-name diabetesmodelo

   az storage blob upload \
     --account-name diabetesmodelo \
     --container-name modelos \
     --name pipeline_diabetes.pkl \
     --file pipeline_diabetes.pkl
   ```

3. Registrar el proveedor de recursos `Microsoft.Web` si no lo esta ya en la suscripcion:

   ```bash
   az provider register --namespace Microsoft.Web
   ```

4. Crear la Function App por CLI (no por el portal web, por las restricciones de plan
   comentadas en la seccion de fricciones). Si la region falla, probar con otra:

   ```bash
   az functionapp create \
     --resource-group diabetes-serverless \
     --consumption-plan-location northeurope \
     --runtime python \
     --runtime-version 3.11 \
     --functions-version 4 \
     --os-type linux \
     --name diabetes-predictor \
     --storage-account diabetesmodelo
   ```

5. Instalar Azure Functions Core Tools, inicializar el proyecto y rellenar
   `local.settings.json` con la cadena de conexion de la Storage Account (este archivo esta
   excluido via `.gitignore` porque contiene credenciales):

   ```bash
   npm install -g azure-functions-core-tools@4 --unsafe-perm true
   func init --worker-runtime python --language python
   ```

   ```json
   {
     "IsEncrypted": false,
     "Values": {
       "AzureWebJobsStorage": "<cadena de conexion de la storage account>",
       "FUNCTIONS_WORKER_RUNTIME": "python"
     }
   }
   ```

6. Desplegar el codigo:

   ```bash
   func azure functionapp publish diabetes-predictor
   ```

7. Verificar con una llamada `curl` al endpoint, como en la seccion de resultado.

## Limitaciones y posibles mejoras

- **Sin autenticacion en el endpoint**: la funcion se despliega con
  `AuthLevel.ANONYMOUS`, por lo que cualquiera con la URL puede invocarla. En un entorno de
  produccion se anadiria autenticacion mediante Azure AD o, como minimo, una function key,
  y se restringiria el acceso por IP o mediante Azure API Management si se necesitara un
  control mas fino.

- **Politica de acceso demasiado amplia**: la connection string usada
  (`AzureWebJobsStorage`) da acceso a toda la Storage Account, no solo al contenedor
  `modelos`. En produccion se usaria una identidad administrada (managed identity) con un
  rol de Azure RBAC limitado a lectura sobre ese contenedor especifico, en lugar de una
  connection string con permisos amplios.

- **Ausencia de tests**: no hay tests automatizados sobre el handler ni sobre el pipeline.
  En un entorno real se anadirian tests unitarios para la logica de validacion de entrada y
  tests de integracion contra un emulador de Storage (Azurite).

- **Ausencia de CI/CD**: el despliegue se realizo manualmente con `func azure functionapp
  publish`. En produccion se automatizaria con GitHub Actions o Azure DevOps, desplegando
  automaticamente en cada push a la rama principal tras pasar los tests.

- **Cold start**: al usar el plan de consumo, la funcion puede sufrir un arranque en frio
  cuando lleva tiempo sin recibir trafico, anadiendo latencia a la primera peticion. Se
  mitigaria pasando a un plan Premium con instancias pre-calentadas, si el caso de uso
  justificara el coste adicional.

## Estructura del repositorio

```
azure-diabetes-serverless/
├── README.md
├── README_Es.md
├── train.py
├── function_app.py
├── requirements.txt
├── host.json
├── .gitignore                  (local.settings.json excluido, contiene credenciales)
└── screenshots/
    ├── 01-blob-storage.png           (contenedor con pipeline_diabetes.pkl subido)
    └── 02-resource-group-created.png (grupo de recursos, presupuesto y contenedor creados)
```
