# Serverless Diabetes Predictor on Azure

A hands-on cloud computing learning project on Microsoft Azure: an end-to-end deployment of a
regression model using Blob Storage and Azure Functions. The use case (a prediction over
scikit-learn's diabetes dataset) is deliberately simple; the goal is not the model, it's
demonstrating practical command of a serverless architecture on Azure.

*(Version en espanol: [README_Es.md](README_Es.md))*

There is an equivalent project built on AWS (S3 + Lambda + API Gateway) in this same
portfolio. The two main differences from that version are covered in the architecture and
reproduction sections below: Azure doesn't need a separate service like API Gateway to expose
the endpoint, and cleaning up resources is simpler thanks to the resource group.

## Architecture

```
Client (curl)
      |
      | POST /api/predict (JSON: {"features": [...]})
      v
Azure Functions (HTTP trigger) -- diabetes-predictor
      |
      | downloads the model (first invocation, then cached in memory)
      v
Azure Blob Storage -- Storage Account: diabetesmodelo
      Container: modelos
      Blob: pipeline_diabetes.pkl
```

The flow works as follows:

1. The trained model (`pipeline_diabetes.pkl`) is uploaded to a Blob Storage container,
   fully decoupled from the function's code.
2. A client sends an HTTP POST request with the dataset's 10 features to `/api/predict`.
3. Azure Functions receives the request through its HTTP trigger. On the first invocation it
   downloads the model blob and loads it into memory; on subsequent invocations it reuses that
   cached copy, avoiding repeated downloads.
4. The function runs the prediction with the pipeline and returns the result as JSON.

**Key difference from the AWS project**: on AWS, API Gateway is needed as a separate layer to
expose the Lambda publicly. On Azure, the HTTP trigger of Functions already acts as the public
entry point: one less piece to set up and maintain.

## Services used and why

- **Azure Blob Storage**: stores the serialized model (`pipeline_diabetes.pkl`, 425 KB). It
  decouples the model from the function's code, so the model can be updated without
  redeploying the function. It's the direct equivalent of S3 on AWS.

- **Azure Functions** (Consumption plan, Linux, Python 3.11): runs the inference code
  serverlessly. Resources are only consumed while a request is being handled; there is no
  permanently running server. It's the equivalent of Lambda on AWS, with the advantage that
  the HTTP trigger already exposes a public URL without needing an additional service.

- **Resource group** (`diabetes-serverless`): a logical container that groups all the
  project's resources. Operational advantage over AWS: deleting the resource group removes
  everything associated with the project in a single operation, instead of deleting each
  service individually.

Services deliberately **not** used:

- **Azure Machine Learning**: the equivalent of SageMaker on AWS. It's a platform designed for
  more complete ML lifecycles (distributed training, experiment tracking, MLOps); it would be
  overkill and unnecessary for a learning project at this scale.
- **API Gateway**: there is no separate service needed for this case, because Azure Functions'
  HTTP trigger fulfills that role natively.

## Model and data

The model is intentionally simple because the focus of the project is the deployment
infrastructure, not predictive performance.

- Dataset: scikit-learn's `diabetes` dataset (`load_diabetes`), 442 samples, 10 numeric
  features, continuous target (a measure of disease progression one year after baseline).
- Split: `train_test_split` with `test_size=0.2` and `random_state=123`.
- Pipeline: `StandardScaler` + `RandomForestRegressor` (`random_state=123`, `max_depth=5`,
  `n_estimators=100`). Scaling is more justified here than in a case like Iris, since this
  dataset's features have very different scales from one another. RandomForest was chosen
  over a single tree to improve the baseline metrics.
- Evaluation: **RMSE 54.01**, **R2 0.537**. A reasonable result for this dataset, which has a
  naturally limited performance ceiling due to its high inherent variance.
- Serialized with `joblib` as `pipeline_diabetes.pkl` (425 KB).

Technical note: unlike the equivalent AWS project (where `load_iris` was used with
`as_frame=True`, introducing a pandas dependency in the pipeline's deserialization), this
project uses `load_diabetes()` without `as_frame`, which returns numpy arrays directly. This
avoids the pandas dependency in the handler and reduces the size of the deployed dependencies.

## Real-world friction

This section documents the concrete problems that came up during deployment and how they were
solved. They're included because they're a real part of what this project taught.

1. **Account setup**: an Azure Free Account was created (200 USD of credit for 30 days, with
   the spending limit enabled by default) and a 5 USD budget alert was configured in Cost
   Management before creating any resource.

2. **Consumption plan not compatible with the free subscription**. The first attempt to
   create the Function App was made from the web portal and failed for two reasons:
   - The "Flex Consumption" plan, which Azure recommends by default for Python, is not
     compatible with the free trial subscription.
   - The "Consumption (Windows)" plan didn't allow selecting Python as the runtime from the
     web interface.

   The fix was to create the Function App directly through the Azure CLI, which does allow
   specifying the runtime and plan explicitly:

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

3. **Region restrictions**. When creating the Function App via CLI, both Spain Central and
   West Europe failed:
   - Spain Central: `Requested features are not supported in region`.
   - West Europe: `The selected region is currently not accepting new customers`.
   - North Europe worked without issues.

   This meant the resource group and Storage Account region (Spain Central) ended up
   different from the Function App's final region (North Europe), something to keep in mind
   when planning real deployments where latency between services matters.

4. **Unregistered resource provider**. The subscription didn't have the `Microsoft.Web`
   provider registered, which is required to create Function Apps via CLI. It was resolved
   with:

   ```bash
   az provider register --namespace Microsoft.Web
   ```

5. **npm permissions when installing Azure Functions Core Tools**. A global install with
   `npm install -g azure-functions-core-tools@4 --unsafe-perm true` failed with an `EACCES`
   permissions error. It was resolved by configuring a global npm directory inside the user's
   home folder (`~/.npm-global`) and adding it to the `PATH` in the fish shell configuration
   (`~/.config/fish/config.fish`), avoiding the use of `sudo` for global Node packages.

6. **Python version warning during deployment**. The CLI warned about a mismatch between the
   local Python version (3.12) and Azure's environment version (3.11). It was an informational
   warning, not a blocking one, and the deployment completed without problems.

7. **Misleading deployment status message**. After running
   `func azure functionapp publish diabetes-predictor`, the CLI showed the message
   `Failed to retrieve remote build status`, which looked like a failure. In reality the CLI
   had simply lost track of the remote build's progress, but the deployment had completed
   successfully in the background, later confirmed with a real call to the endpoint:

   ```bash
   az functionapp show --name diabetes-predictor --resource-group diabetes-serverless --query "state"
   "Running"
   ```

## Result

End-to-end verification with a real call from a local terminal:

```bash
curl -X POST "https://diabetes-predictor.azurewebsites.net/api/predict" \
  -H "Content-Type: application/json" \
  -d '{"features": [0.038, 0.050, 0.061, 0.021, -0.044, -0.034, -0.043, -0.002, 0.019, -0.017]}'
```

Response:

```json
{"prediction": 188.19, "note": "Predicted disease progression score (continuous value)"}
```

### Screenshots

![Blob Storage container with the model uploaded](screenshots/01-blob-storage.png)
*The `modelos` container in the `diabetesmodelo` Storage Account, with `pipeline_diabetes.pkl` uploaded.*

![Resource group, budget alert and container created](screenshots/02-resource-group-created.png)
*Azure Portal notifications confirming the creation of the resource group, the budget alert and the storage container.*

## How to reproduce it

A high-level guide, aimed at someone who already has some prior Azure knowledge. The least
obvious step, and the one that caused the most friction, is creating the Function App: doing
it through the CLI instead of the web portal.

1. Train the model and generate the artifact:

   ```bash
   python train.py
   ```

2. Create the resource group and the Storage Account, and upload the model to the container:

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

3. Register the `Microsoft.Web` resource provider if it isn't already registered on the
   subscription:

   ```bash
   az provider register --namespace Microsoft.Web
   ```

4. Create the Function App via CLI (not through the web portal, for the plan restrictions
   noted in the friction section above). If the region fails, try another one:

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

5. Install Azure Functions Core Tools, initialize the project and fill in
   `local.settings.json` with the Storage Account connection string (this file is excluded
   via `.gitignore` since it holds credentials):

   ```bash
   npm install -g azure-functions-core-tools@4 --unsafe-perm true
   func init --worker-runtime python --language python
   ```

   ```json
   {
     "IsEncrypted": false,
     "Values": {
       "AzureWebJobsStorage": "<storage account connection string>",
       "FUNCTIONS_WORKER_RUNTIME": "python"
     }
   }
   ```

6. Deploy the code:

   ```bash
   func azure functionapp publish diabetes-predictor
   ```

7. Verify with a `curl` call to the endpoint, as shown in the Result section.

## Limitations and possible improvements

- **No authentication on the endpoint**: the function is deployed with
  `AuthLevel.ANONYMOUS`, so anyone with the URL can invoke it. In a production environment,
  authentication would be added via Azure AD, or at minimum a function key, and access would
  be restricted by IP or through Azure API Management if finer control were needed.

- **Overly broad access policy**: the connection string used
  (`AzureWebJobsStorage`) grants access to the entire Storage Account, not just the `modelos`
  container. In production, a managed identity would be used with an Azure RBAC role scoped to
  read-only access on that specific container, instead of a connection string with broad
  permissions.

- **No automated tests**: there are no automated tests for the handler or the pipeline. In a
  real environment, unit tests would be added for the input validation logic, along with
  integration tests against a Storage emulator (Azurite).

- **No CI/CD**: the deployment was done manually with `func azure functionapp publish`. In
  production this would be automated with GitHub Actions or Azure DevOps, deploying
  automatically on every push to the main branch after passing the tests.

- **Cold start**: using the Consumption plan, the function can suffer a cold start when it
  hasn't received traffic for a while, adding latency to the first request. This would be
  mitigated by moving to a Premium plan with pre-warmed instances, if the use case justified
  the extra cost.

## Repository structure

```
azure-diabetes-serverless/
├── README.md
├── README_Es.md
├── train.py
├── function_app.py
├── requirements.txt
├── host.json
├── .gitignore                  (local.settings.json excluded, contains credentials)
└── screenshots/
    ├── 01-blob-storage.png          (container with pipeline_diabetes.pkl uploaded)
    └── 02-resource-group-created.png (resource group, budget and container creation confirmed)
```
