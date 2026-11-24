require 'json'

Gitlab::Database.add_post_migrate_path_to_rails(force: true)
databases = Gitlab::Database.database_base_models.filter_map do |name, model|
  next unless Gitlab::Database.has_database?(name)

  connection = model.connection
  context = if model.connection_pool.respond_to?(:migration_context)
              model.connection_pool.migration_context
            else
              connection.migration_context
            end
  paths = context.migrations_paths.map { |path| File.expand_path(path, Rails.root) }
  %w[db/migrate db/post_migrate].each do |path|
    absolute = Rails.root.join(path).to_s
    raise 'Unknown migration paths' unless paths.include?(absolute) && File.readable?(absolute)
  end
  raise 'No migration files found' if context.migrations.empty?
  states = Gitlab::Database::BackgroundMigration::BatchedMigration.state_machines.fetch(:status).states
  complete = [states[:finished].value, states[:finalized].value]
  raise 'Unknown migration states' unless complete.all? { |value| value.is_a?(Integer) }
  rows = connection.select_all(<<~SQL)
    SELECT status, COUNT(*) AS count
    FROM batched_background_migrations
    GROUP BY status
  SQL
  host = model.connection_db_config.configuration_hash[:host].to_s
  {
    name: name.to_s,
    schema_complete: !context.needs_migration?,
    background_remaining: rows.reject { |row| complete.include?(row['status']) }.sum { |row| row['count'].to_i },
    endpoint: (host.start_with?('/') || ['localhost', '127.0.0.1', '::1'].include?(host)) ? 'local' : 'external_or_unknown'
  }
end
storages = Gitlab.config.repositories.storages.map do |name, storage|
  { name: name.to_s, endpoint: storage.gitaly_address.to_s.start_with?('unix:') ? 'local' : 'external_or_unknown' }
end
object_stores = {}
%w[object_store artifacts lfs uploads packages external_diffs terraform_state ci_secure_files dependency_proxy].each do |name|
  section = Gitlab.config[name]
  store = name == 'object_store' ? section : section&.[]('object_store')
  object_stores[name] = store&.[]('enabled') == true ? 'external' : 'local_or_unconfigured'
end
puts 'GITLAB_PATCH_JSON=' + JSON.generate({
  databases: databases,
  storages: storages,
  object_stores: object_stores,
  backup_path: Gitlab.config.backup.path.to_s,
  recovery_coverage: 'Operator confirmation required for databases, repository volumes, object storage, registry, Redis, and external keys.'
})
