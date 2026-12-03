require 'xcodeproj'

root = File.expand_path(__dir__)
project = Xcodeproj::Project.new(File.join(root, 'BecomeSwiftUIDemo.xcodeproj'))
project.root_object.attributes['LastUpgradeCheck'] = '2700'
target = project.new_target(:application, 'BecomeSwiftUIDemo', :ios, '16.0')
target.product_reference.name = 'BecomeSwiftUIDemo.app'

app = project.main_group.new_group('App', 'App')
%w[AppDelegate.swift SceneDelegate.swift BecomeSwiftUIScreen.swift BecomeSDKBridge.swift].each do |name|
  target.source_build_phase.add_file_reference(app.new_file(name))
end
app.new_file('Info.plist')
%w[Secrets.plist com.become.document.key.txt].each do |name|
  next unless File.file?(File.join(root, 'App', name))

  target.resources_build_phase.add_file_reference(app.new_file(name))
end

{
  'Localizable.strings' => %w[en es es-419],
  'InfoPlist.strings' => %w[es es-419]
}.each do |name, locales|
  group = app.new_variant_group(name)
  locales.each do |locale|
    ref = group.new_file("#{locale}.lproj/#{name}")
    ref.name = locale
  end
  target.resources_build_phase.add_file_reference(group)
end

reference = project.new(Xcodeproj::Project::Object::XCRemoteSwiftPackageReference)
reference.repositoryURL = 'https://github.com/Becomedigital/BecomeDigitalSDKAutDirectPro-iOS'
reference.requirement = { 'kind' => 'exactVersion', 'version' => '3.5.2-rc.2' }
project.root_object.package_references << reference
product = project.new(Xcodeproj::Project::Object::XCSwiftPackageProductDependency)
product.package = reference
product.product_name = 'BDIdentityVerification'
target.package_product_dependencies << product
build_file = project.new(Xcodeproj::Project::Object::PBXBuildFile)
build_file.product_ref = product
target.frameworks_build_phase.files << build_file

target.build_configurations.each do |configuration|
  configuration.build_settings.merge!({
    'PRODUCT_BUNDLE_IDENTIFIER' => ENV.fetch('BECOME_DEMO_BUNDLE_ID', 'com.example.become.legacy.demo'),
    'INFOPLIST_FILE' => 'App/Info.plist',
    'GENERATE_INFOPLIST_FILE' => 'NO',
    'SWIFT_VERSION' => '5.0',
    'TARGETED_DEVICE_FAMILY' => '1',
    'IPHONEOS_DEPLOYMENT_TARGET' => '16.0',
    'CODE_SIGN_STYLE' => 'Automatic',
    'ALWAYS_EMBED_SWIFT_STANDARD_LIBRARIES' => 'YES'
  })
end
project.save
