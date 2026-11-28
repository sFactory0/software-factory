# Resource Plane

Application databases and object storage, their access credentials, and the interfaces for managing them. Shared terms, including Factory Host, Host Ingress Proxy, Resource Plane Project, Resources Dashboard, and Resource Plane Management API, are defined in the [factory glossary](../GLOSSARY.md).

## Language

### Application resources

**Database**:
An isolated PostgreSQL database belonging to a Resource Plane Project, accessed through its dedicated Resource Role.
_Avoid_: Cluster, server

**Object Storage**:
An S3-compatible bucket belonging to a Resource Plane Project, with its own Storage Credentials.
_Avoid_: File share, volume

**Resource Role**:
A PostgreSQL login dedicated to a Database, with access restricted to that Database.

**Storage Credentials**:
The application connection details and access keys issued for one Object Storage bucket.

**Storage Lifecycle Operation**:
A recoverable request to create or delete an Object Storage, retaining its identity and progress until the request completes.
_Avoid_: Storage job, bucket task, provisioning attempt

**System Database**:
The Resource Plane's internal PostgreSQL database (`neon_control_plane`) storing Resource Plane Projects, resource definitions, credentials, and Storage Lifecycle Operations, separate from application Databases.
_Avoid_: State db, config store

### Console features

**SQL Scratchpad**:
The Resources Dashboard's query editor for running SQL against provisioned Databases.
_Avoid_: Scratchpad (without SQL)

**Object Browser**:
The Resources Dashboard's file explorer for inspecting and managing the contents of provisioned Object Storage buckets.

### Management access

**Admin Token**:
The management credential authorizing access to the Resource Plane Management API.

**Resources Dashboard Credentials**:
The shared browser sign-in credentials for the Resources Dashboard, Factory Dashboard, and Dashboard Deployer, separate from application database and storage credentials.
_Avoid_: Resource Plane Console Credentials, Control Plane Credentials, unqualified dashboard login

**Master Database Credentials**:
The internal administrative credentials for provisioning Databases and managing their Resource Roles.

**Storage Admin Credentials**:
The internal administrative credentials for provisioning Object Storage buckets and their bucket-scoped Storage Credentials.
