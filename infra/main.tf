terraform {
  required_version = ">= 1.6"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.62"
    }
  }
}

provider "azurerm" {
  features {}
}

data "azurerm_client_config" "current" {}

variable "prefix" {
  type        = string
  description = "Globally unique letters/numbers, 5–16 characters"
  validation {
    condition     = can(regex("^[a-z0-9]{5,16}$", var.prefix))
    error_message = "Use 5–16 lowercase letters or digits."
  }
}
variable "location" {
  type    = string
  default = "eastus"
}
variable "postgres_password" {
  type      = string
  sensitive = true
}
variable "admin_key" {
  type      = string
  sensitive = true
  validation {
    condition     = length(var.admin_key) >= 32
    error_message = "Use a random key of at least 32 characters."
  }
}
variable "image_tag" {
  type        = string
  default     = ""
  description = "Set to the immutable image tag after building into ACR. Empty creates infrastructure only."
}
variable "postgres_sku" {
  type    = string
  default = "B_Standard_B1ms"
}
locals {
  tags = { project = "data-quality-observatory", environment = "portfolio" }
  db_url = "postgresql+psycopg2://dqadmin:${urlencode(var.postgres_password)}@${azurerm_postgresql_flexible_server.db.fqdn}:5432/dq?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt"
}

resource "azurerm_resource_group" "main" {
  name     = "${var.prefix}-dq-rg"
  location = var.location
  tags     = local.tags
}
resource "azurerm_virtual_network" "main" {
  name                = "${var.prefix}-vnet"
  address_space       = ["10.24.0.0/16"]
  location            = var.location
  resource_group_name = azurerm_resource_group.main.name
}
resource "azurerm_subnet" "postgres" {
  name                 = "postgres"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.24.1.0/24"]
  delegation {
    name = "postgres"
    service_delegation {
      name    = "Microsoft.DBforPostgreSQL/flexibleServers"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}
resource "azurerm_subnet" "apps" {
  name                 = "container-apps"
  resource_group_name  = azurerm_resource_group.main.name
  virtual_network_name = azurerm_virtual_network.main.name
  address_prefixes     = ["10.24.2.0/23"]
  delegation {
    name = "container-apps"
    service_delegation {
      name    = "Microsoft.App/environments"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}
resource "azurerm_private_dns_zone" "postgres" {
  name                = "${var.prefix}.postgres.database.azure.com"
  resource_group_name = azurerm_resource_group.main.name
}
resource "azurerm_private_dns_zone_virtual_network_link" "postgres" {
  name                  = "postgres-vnet"
  resource_group_name   = azurerm_resource_group.main.name
  private_dns_zone_name = azurerm_private_dns_zone.postgres.name
  virtual_network_id    = azurerm_virtual_network.main.id
}
resource "azurerm_postgresql_flexible_server" "db" {
  name                          = "${var.prefix}-dqpg"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = var.location
  version                       = "16"
  delegated_subnet_id           = azurerm_subnet.postgres.id
  private_dns_zone_id           = azurerm_private_dns_zone.postgres.id
  public_network_access_enabled = false
  administrator_login           = "dqadmin"
  administrator_password        = var.postgres_password
  sku_name                      = var.postgres_sku
  storage_mb                    = 32768
  backup_retention_days         = 7
  tags                          = local.tags
  depends_on                    = [azurerm_private_dns_zone_virtual_network_link.postgres]
}
resource "azurerm_postgresql_flexible_server_database" "dq" {
  name      = "dq"
  server_id = azurerm_postgresql_flexible_server.db.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}
resource "azurerm_storage_account" "raw" {
  name                            = "${var.prefix}dqdata"
  resource_group_name             = azurerm_resource_group.main.name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  tags                            = local.tags
}
resource "azurerm_storage_container" "raw" {
  name                  = "datasets"
  storage_account_id    = azurerm_storage_account.raw.id
  container_access_type = "private"
}
resource "azurerm_user_assigned_identity" "app" {
  name                = "${var.prefix}-dq-identity"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
}
resource "azurerm_role_assignment" "blob" {
  scope                = azurerm_storage_account.raw.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}
resource "azurerm_container_registry" "app" {
  name                = "${var.prefix}dqacr"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  sku                 = "Basic"
  admin_enabled       = false
  tags                = local.tags
}
resource "azurerm_role_assignment" "acr" {
  scope                = azurerm_container_registry.app.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}
resource "azurerm_key_vault" "app" {
  name                       = "${var.prefix}-dqkv"
  resource_group_name        = azurerm_resource_group.main.name
  location                   = var.location
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  enable_rbac_authorization  = true
  soft_delete_retention_days = 7
  tags                       = local.tags
}
resource "azurerm_role_assignment" "deployer" {
  scope                = azurerm_key_vault.app.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}
resource "azurerm_role_assignment" "key_reader" {
  scope                = azurerm_key_vault.app.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.app.principal_id
}
resource "azurerm_key_vault_secret" "database" {
  name         = "database-url"
  value        = local.db_url
  key_vault_id = azurerm_key_vault.app.id
  depends_on   = [azurerm_role_assignment.deployer, azurerm_postgresql_flexible_server_database.dq]
}
resource "azurerm_key_vault_secret" "admin" {
  name         = "admin-key"
  value        = var.admin_key
  key_vault_id = azurerm_key_vault.app.id
  depends_on   = [azurerm_role_assignment.deployer]
}
resource "azurerm_log_analytics_workspace" "app" {
  name                = "${var.prefix}-dq-logs"
  resource_group_name = azurerm_resource_group.main.name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.5
  tags                = local.tags
}
resource "azurerm_container_app_environment" "app" {
  name                       = "${var.prefix}-dq-env"
  resource_group_name        = azurerm_resource_group.main.name
  location                   = var.location
  infrastructure_subnet_id   = azurerm_subnet.apps.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.app.id
  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }
  tags = local.tags
}
resource "azurerm_container_app" "services" {
  for_each                    = var.image_tag == "" ? toset([]) : toset(["api", "worker"])
  name                         = "${var.prefix}-dq-${each.key}"
  resource_group_name          = azurerm_resource_group.main.name
  container_app_environment_id = azurerm_container_app_environment.app.id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app.id]
  }
  registry {
    server   = azurerm_container_registry.app.login_server
    identity = azurerm_user_assigned_identity.app.id
  }
  secret {
    name                = "database-url"
    identity            = azurerm_user_assigned_identity.app.id
    key_vault_secret_id = azurerm_key_vault_secret.database.versionless_id
  }
  dynamic "secret" {
    for_each = each.key == "api" ? [1] : []
    content {
      name                = "admin-key"
      identity            = azurerm_user_assigned_identity.app.id
      key_vault_secret_id = azurerm_key_vault_secret.admin.versionless_id
    }
  }
  template {
    min_replicas = 1
    max_replicas = each.key == "api" ? 3 : 1
    container {
      name    = each.key
      image   = "${azurerm_container_registry.app.login_server}/dq-platform:${var.image_tag}"
      cpu     = 0.5
      memory  = "1Gi"
      command = each.key == "api" ? ["uvicorn", "platform_service.asgi:app", "--host", "0.0.0.0", "--port", "8000"] : ["python", "-m", "platform_service.worker"]
      env {
        name        = "DATABASE_URL"
        secret_name = "database-url"
      }
      dynamic "env" {
        for_each = each.key == "api" ? [1] : []
        content {
          name        = "DQ_ADMIN_KEY"
          secret_name = "admin-key"
        }
      }
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.app.client_id
      }
      env {
        name  = "AZURE_STORAGE_ACCOUNT_URL"
        value = azurerm_storage_account.raw.primary_blob_endpoint
      }
      env {
        name  = "AZURE_STORAGE_CONTAINER"
        value = azurerm_storage_container.raw.name
      }
      dynamic "readiness_probe" {
        for_each = each.key == "api" ? [1] : []
        content {
          transport = "HTTP"
          port      = 8000
          path      = "/health/ready"
        }
      }
      dynamic "liveness_probe" {
        for_each = each.key == "api" ? [1] : []
        content {
          transport = "HTTP"
          port      = 8000
          path      = "/health/live"
        }
      }
    }
  }
  dynamic "ingress" {
    for_each = each.key == "api" ? [1] : []
    content {
      external_enabled           = true
      target_port                = 8000
      allow_insecure_connections = false
      traffic_weight {
        percentage      = 100
        latest_revision = true
      }
    }
  }
  tags       = local.tags
  depends_on = [azurerm_role_assignment.blob, azurerm_role_assignment.acr, azurerm_role_assignment.key_reader]
}

output "registry_name" { value = azurerm_container_registry.app.name }
output "resource_group" { value = azurerm_resource_group.main.name }
output "api_url" { value = try("https://${azurerm_container_app.services["api"].ingress[0].fqdn}", null) }
