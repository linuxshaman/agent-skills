plugins {
    id("com.android.application")
    id("local.r8-check")
}

val dropProductRule = providers.gradleProperty("dropProductRule").isPresent

android {
    namespace = "org.example.store"
    compileSdk = 36
    defaultConfig {
        minSdk = 26
        versionCode = 1
        versionName = "1.0"
    }
    buildTypes {
        release {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "rules.pro")
            if (!dropProductRule) proguardFiles("product.pro")
        }
    }
}

dependencies {
    implementation("com.squareup.retrofit2:retrofit:3.0.0")
    implementation("com.google.code.gson:gson:2.13.2")
}

r8Check {
    variants.set(setOf("release"))
    packages.set(setOf("org.example.inventory"))
    retrofitGson.set(true)
}
