plugins {
    id("com.android.application")
    id("kotlin-android")
    id("org.jetbrains.compose")
    id("com.google.gms.google-services")
    id("com.google.firebase.crashlytics")
}

android {
    compileSdkVersion 33
    defaultConfig {
        applicationId = "com.omni.ai"
        minSdkVersion 21
        targetSdkVersion 33
        versionCode 1
        versionName = "1.0"
    }
    buildFeatures {
        viewBinding = true
        compose = true
    }
    buildTypes {
        release {
            minifyEnabled false
            proguardFiles getDefaultProguardFile("proguard-android-optimize.txt"), getDefaultProguardFile("proguard-rules.pro")
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.9.0")
    implementation("androidx.compose.ui:ui:1.3.2")
    implementation("androidx.compose.material:material:1.3.2")
    implementation("androidx.compose.ui:ui-tooling-preview:1.3.2")
    implementation("androidx.compose.material3:material3:1.0.0-beta01")
    implementation("androidx.navigation:navigation-compose:2.4.2")
    implementation("androidx.activity:activity-compose:1.6.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.5.1")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.5.1")
    implementation("androidx.lifecycle:lifecycle-livedata-ktx:2.5.1")
    implementation("androidx.recyclerview:recyclerview:1.3.0")
    implementation("com.google.android.material:material:1.7.0")
    implementation("com.google.code.gson:gson:2.9.3")
    implementation("com.squareup.retrofit2:retrofit:2.9.0")
    implementation("com.squareup.retrofit2:converter-gson:2.9.0")
    implementation("io.coil-kt:coil:2.2.1")
    implementation("com.google.firebase:firebase-analytics-ktx:25.1.1")
    implementation("com.google.firebase:firebase-auth-ktx:25.0.0")
    implementation("com.google.firebase:firebase-storage-ktx:25.1.0")
    implementation("com.google.firebase:firebase-database-ktx:25.0.0")
    implementation("com.google.firebase:firebase-firestore-ktx:25.0.0")
    implementation("com.google.firebase:firebase-messaging-ktx:25.0.0")
    implementation("com.google.firebase:firebase-perf-ktx:25.0.0")
}
apply plugin: "com.google.gms.google-services"
apply plugin: "com.google.firebase.crashlytics"