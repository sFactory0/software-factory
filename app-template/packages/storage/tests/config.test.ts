import { describe, expect, it } from "vitest";
import { DEFAULT_LOCAL_STORAGE, resolveStorageConfig } from "../src/index.js";

const STAGING = {
  AWS_ACCESS_KEY_ID: "key-id",
  AWS_SECRET_ACCESS_KEY: "secret",
  AWS_ENDPOINT_URL_S3: "https://s3.example.test",
  AWS_REGION: "eu-west-1",
  S3_BUCKET_NAME: "my-app-files",
};

describe("resolveStorageConfig", () => {
  it("reads the AWS SDK variables Provisioning records in staging.env", () => {
    expect(resolveStorageConfig(STAGING)).toEqual({
      accessKeyId: "key-id",
      secretAccessKey: "secret",
      endpoint: "https://s3.example.test",
      region: "eu-west-1",
      bucket: "my-app-files",
    });
  });

  it("uses the Local Environment object storage when no endpoint is set", () => {
    expect(resolveStorageConfig({})).toEqual(DEFAULT_LOCAL_STORAGE);
    expect(resolveStorageConfig({ AWS_ENDPOINT_URL_S3: "  " })).toEqual(
      DEFAULT_LOCAL_STORAGE,
    );
    // Stray credentials without an endpoint do not leak into the local config.
    expect(resolveStorageConfig({ AWS_ACCESS_KEY_ID: "x" })).toEqual(
      DEFAULT_LOCAL_STORAGE,
    );
  });

  it("defaults the region to us-east-1", () => {
    const { AWS_REGION: _region, ...env } = STAGING;
    expect(resolveStorageConfig(env).region).toBe("us-east-1");
  });

  it("names every missing variable once an endpoint is set", () => {
    expect(() =>
      resolveStorageConfig({ AWS_ENDPOINT_URL_S3: STAGING.AWS_ENDPOINT_URL_S3 }),
    ).toThrow(
      "AWS_ENDPOINT_URL_S3 is set but AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, S3_BUCKET_NAME are not",
    );
    const { S3_BUCKET_NAME: _bucket, ...env } = STAGING;
    expect(() => resolveStorageConfig(env)).toThrow(
      "AWS_ENDPOINT_URL_S3 is set but S3_BUCKET_NAME is not",
    );
  });

  it("supports the create-s3 --prefix scoping", () => {
    const scoped = Object.fromEntries(
      Object.entries(STAGING).map(([name, value]) => [`ASSETS_${name}`, value]),
    );
    expect(resolveStorageConfig(scoped, { prefix: "ASSETS_" }).bucket).toBe(
      "my-app-files",
    );
    // Unprefixed variables belong to another bucket and are ignored.
    expect(resolveStorageConfig({ ...STAGING, ...scoped, S3_BUCKET_NAME: "other" }, { prefix: "ASSETS_" }).bucket).toBe(
      "my-app-files",
    );
    expect(() =>
      resolveStorageConfig({ ASSETS_AWS_ENDPOINT_URL_S3: "https://s3.example.test" }, { prefix: "ASSETS_" }),
    ).toThrow("ASSETS_AWS_ENDPOINT_URL_S3 is set but ASSETS_AWS_ACCESS_KEY_ID");
  });
});
