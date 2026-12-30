plugins {
    `kotlin-dsl`
    `java-gradle-plugin`
}

gradlePlugin {
    plugins {
        register("r8Check") {
            id = "local.r8-check"
            implementationClass = "r8check.R8CheckPlugin"
        }
    }
}

dependencies {
    // Match this compile-only dependency to the consuming Android Gradle Plugin.
    compileOnly("com.android.tools.build:gradle-api:9.2.1")
    implementation("org.ow2.asm:asm-tree:9.9")
    implementation("com.android.tools.smali:smali-dexlib2:3.0.9")
    testImplementation("junit:junit:4.13.2")
}
