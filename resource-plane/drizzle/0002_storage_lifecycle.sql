CREATE TABLE "storage_operations" (
	"id" uuid PRIMARY KEY NOT NULL,
	"project_id" uuid NOT NULL,
	"bucket_name" text NOT NULL,
	"access_key_id" text NOT NULL,
	"secret_access_key" text NOT NULL,
	"endpoint" text NOT NULL,
	"region" text NOT NULL,
	"ownership_token" uuid,
	"kind" text NOT NULL,
	"stage" text NOT NULL,
	"identity_name" text NOT NULL,
	"last_error" text,
	"created_at" timestamp NOT NULL,
	"updated_at" timestamp DEFAULT now() NOT NULL,
	CONSTRAINT "storage_operations_bucket_name_unique" UNIQUE("bucket_name")
);
--> statement-breakpoint
ALTER TABLE "object_storages" ADD COLUMN "ownership_token" uuid;