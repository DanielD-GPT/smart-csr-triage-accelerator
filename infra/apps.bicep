param stem string
param location string
param tags object
param prod bool
param subnet string
param endpointsSubnet string
param vnetId string
param workspaceId string
param app array
param appImage string
param registry string
param busName string
param queue string
param database string
param cosmosEndpoint string
param searchEndpoint string
param foundryEndpoint string
param vaultUrl string
param reviewerClientId string
param reviewerGroupId string
param reviewerTenantId string
param serviceNowOrigin string
param serviceNowClientId string
param reviewerSecretUri string
param intakeApiClientId string
param workflowPrincipalId string
param rawEndpoint string
@secure()
param appInsights string

var privateNetwork = !empty(subnet)
var deployWorkloads = !empty(appImage) && !empty(reviewerClientId) && !empty(reviewerGroupId) && !empty(reviewerSecretUri)
var deployIntake = !empty(appImage) && !empty(intakeApiClientId) && !empty(workflowPrincipalId)
var baseEnv = items({
  BACKEND: 'azure'
  RUN_MODE: 'shadow'
  LLM_MODE: 'foundry'
  SERVICEBUS_NAMESPACE: '${busName}.servicebus.windows.net'
  SERVICEBUS_QUEUE: queue
  COSMOS_ENDPOINT: cosmosEndpoint
  COSMOS_DATABASE: database
  SEARCH_ENDPOINT: searchEndpoint
  FOUNDRY_PROJECT_ENDPOINT: foundryEndpoint
  KEY_VAULT_URL: vaultUrl
  SERVICENOW_MODE: 'live'
  SERVICENOW_URL: serviceNowOrigin
  SERVICENOW_CLIENT_ID: serviceNowClientId
  APPLICATIONINSIGHTS_CONNECTION_STRING: appInsights
})
var envVars = [for entry in baseEnv: { name: entry.key, value: entry.value }]
var resources = { cpu: json('0.5'), memory: '1Gi' }
var services = [
  { name: 'worker', command: ['python', '-m', 'jobs.run_worker'] }
  { name: 'reviewer', command: ['python', '-m', 'uvicorn', 'reviewer_app.app:app', '--host', '0.0.0.0', '--port', '8000'] }
]
var scheduled = [
  { name: 'sync', command: 'jobs.servicenow_sync', cron: '*/2 * * * *', identity: 2 }
  { name: 'reconcile', command: 'jobs.reconciliation', cron: '15 2 * * *', identity: 3 }
  { name: 'flush', command: 'jobs.flush_groups', cron: '* * * * *', identity: 3 }
]

resource env 'Microsoft.App/managedEnvironments@2025-07-01' = {
  name: '${stem}-aca'
  location: location
  tags: tags
  properties: {
    zoneRedundant: prod
    publicNetworkAccess: privateNetwork ? 'Disabled' : 'Enabled'
    vnetConfiguration: privateNetwork ? {
      infrastructureSubnetId: subnet
      internal: false
    } : null
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    appLogsConfiguration: { destination: 'azure-monitor' }
  }
}
resource diag 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'logs'
  scope: env
  properties: {
    workspaceId: workspaceId
    logAnalyticsDestinationType: 'Dedicated'
    logs: [
      { category: 'ContainerAppConsoleLogs', enabled: true }
      { category: 'ContainerAppSystemLogs', enabled: true }
    ]
  }
}
resource endpoint 'Microsoft.Network/privateEndpoints@2024-01-01' = if (privateNetwork) {
  name: '${stem}-apps-pe'
  location: location
  tags: tags
  properties: {
    subnet: { id: endpointsSubnet }
    privateLinkServiceConnections: [{
      name: 'apps'
      properties: { privateLinkServiceId: env.id, groupIds: ['managedEnvironments'] }
    }]
  }
}
resource dns 'Microsoft.Network/privateDnsZones@2020-06-01' = if (privateNetwork) {
  name: 'privatelink.${location}.azurecontainerapps.io'
  location: 'global'
  tags: tags
}
resource dnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = if (privateNetwork) {
  parent: dns
  name: '${stem}-link'
  location: 'global'
  properties: { registrationEnabled: false, virtualNetwork: { id: vnetId } }
}
resource zoneGroup 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-01-01' = if (privateNetwork) {
  parent: endpoint
  name: 'default'
  properties: { privateDnsZoneConfigs: [{ name: 'apps', properties: { privateDnsZoneId: dns.id } }] }
}

resource servicesApps 'Microsoft.App/containerApps@2025-01-01' = [for (service, i) in services: if (deployWorkloads) {
  name: '${stem}-${service.name}'
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${app[i].id}': {} } }
  properties: {
    environmentId: env.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: i == 1 ? { external: true, targetPort: 8000, allowInsecure: false } : null
      registries: [{ server: registry, identity: app[i].id }]
      secrets: i == 1 ? [{
        name: 'reviewer-entra'
        keyVaultUrl: reviewerSecretUri
        identity: app[i].id
      }] : []
    }
    template: {
      containers: [{
        name: service.name
        image: appImage
        command: service.command
        resources: resources
        env: concat(envVars, [
          { name: 'AZURE_CLIENT_ID', value: app[i].client }
        ], i == 1 ? [
          { name: 'REVIEWER_GROUP_ID', value: reviewerGroupId }
          { name: 'REVIEWER_TENANT_ID', value: reviewerTenantId }
          { name: 'REVIEWER_URL', value: 'https://${stem}-reviewer.${env.properties.defaultDomain}' }
          { name: 'REVIEWER_ENTRA_SECRET', secretRef: 'reviewer-entra' }
        ] : [])
        probes: i == 1 ? [{
          type: 'Readiness'
          httpGet: { path: '/health', port: 8000 }
          periodSeconds: 10
        }] : []
      }]
      scale: {
        minReplicas: prod ? 2 : 1
        maxReplicas: i == 0 ? 10 : 3
        rules: i == 0 ? [{
          name: 'servicebus'
          // VERIFY: Confirm the scaler can read queue metrics with the scoped identity.
          custom: {
            type: 'azure-servicebus'
            identity: app[i].id
            metadata: { namespace: busName, queueName: queue, messageCount: '5' }
          }
        }] : []
      }
    }
  }
}]

resource auth 'Microsoft.App/containerApps/authConfigs@2025-01-01' = if (deployWorkloads) {
  parent: servicesApps[1]
  name: 'current'
  properties: {
    platform: { enabled: true }
    globalValidation: {
      unauthenticatedClientAction: 'RedirectToLoginPage'
      redirectToProvider: 'azureactivedirectory'
      excludedPaths: ['/health']
    }
    httpSettings: { requireHttps: true }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: reviewerClientId
          clientSecretSettingName: 'REVIEWER_ENTRA_SECRET'
          openIdIssuer: '${environment().authentication.loginEndpoint}${reviewerTenantId}/v2.0'
        }
        validation: { allowedAudiences: [reviewerClientId] }
      }
    }
    login: { tokenStore: { enabled: false } }
  }
}

resource intakeApp 'Microsoft.App/containerApps@2025-01-01' = if (deployIntake) {
  name: '${stem}-intake'
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${app[4].id}': {} } }
  properties: {
    environmentId: env.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: true, targetPort: 8000, allowInsecure: false }
      registries: [{ server: registry, identity: app[4].id }]
    }
    template: {
      scale: { minReplicas: prod ? 2 : 1, maxReplicas: 5 }
      containers: [{
        name: 'intake'
        image: appImage
        command: ['python', '-m', 'uvicorn', 'jobs.intake_api:app', '--host', '0.0.0.0', '--port', '8000']
        resources: resources
        env: concat(envVars, [
          { name: 'AZURE_CLIENT_ID', value: app[4].client }
          { name: 'RAW_STORAGE_ENDPOINT', value: rawEndpoint }
          { name: 'INTAKE_PRINCIPAL_ID', value: workflowPrincipalId }
          { name: 'REVIEWER_TENANT_ID', value: reviewerTenantId }
        ])
      }]
    }
  }
}
resource intakeAuth 'Microsoft.App/containerApps/authConfigs@2025-01-01' = if (deployIntake) {
  parent: intakeApp
  name: 'current'
  properties: {
    platform: { enabled: true }
    globalValidation: { unauthenticatedClientAction: 'Return401', excludedPaths: ['/health'] }
    httpSettings: { requireHttps: true }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: intakeApiClientId
          openIdIssuer: '${environment().authentication.loginEndpoint}${reviewerTenantId}/v2.0'
        }
        validation: { allowedAudiences: [intakeApiClientId, 'api://${intakeApiClientId}'] }
      }
    }
  }
}

resource jobs 'Microsoft.App/jobs@2025-01-01' = [for job in scheduled: if (deployWorkloads && !empty(serviceNowOrigin)) {
  name: '${stem}-${job.name}'
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${app[job.identity].id}': {} } }
  properties: {
    environmentId: env.id
    configuration: {
      triggerType: 'Schedule'
      replicaTimeout: 105
      replicaRetryLimit: 0
      registries: [{ server: registry, identity: app[job.identity].id }]
      scheduleTriggerConfig: { cronExpression: job.cron, parallelism: 1, replicaCompletionCount: 1 }
    }
    template: {
      containers: [{
        name: job.name
        image: appImage
        command: ['python', '-m', job.command]
        resources: resources
        env: concat(envVars, [{ name: 'AZURE_CLIENT_ID', value: app[job.identity].client }])
      }]
    }
  }
}]
output environment string = env.name
output intakeUrl string = deployIntake ? 'https://${intakeApp!.properties.configuration.ingress.fqdn}/intake' : ''
output reviewerUrl string = deployWorkloads ? 'https://${servicesApps[1]!.properties.configuration.ingress.fqdn}' : ''
