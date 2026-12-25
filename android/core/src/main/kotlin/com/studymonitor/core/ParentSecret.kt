package com.studymonitor.core

import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec

/** Salted PBKDF2 hashes for the parent password and the recovery code. */
object ParentSecret {
    const val MIN_PASSWORD_LENGTH = 8
    private const val ALGORITHM = "PBKDF2WithHmacSHA256"
    private const val ITERATIONS = 210_000
    private const val KEY_BITS = 256

    // No 0/O, 1/I/L or U/V: the code is written down and typed by hand.
    private const val CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTWXYZ"
    private const val CODE_LENGTH = 16

    fun hash(secret: String, iterations: Int = ITERATIONS): String {
        val salt = ByteArray(16).also(SecureRandom()::nextBytes)
        val encoder = Base64.getEncoder()
        return "$iterations:${encoder.encodeToString(salt)}:${encoder.encodeToString(derive(secret, salt, iterations))}"
    }

    fun matches(secret: String, stored: String): Boolean {
        val parts = stored.split(":")
        if (parts.size != 3 || secret.isEmpty()) return false
        val iterations = parts[0].toIntOrNull() ?: return false
        val decoder = Base64.getDecoder()
        return MessageDigest.isEqual(decoder.decode(parts[2]), derive(secret, decoder.decode(parts[1]), iterations))
    }

    fun newRecoveryCode(): String {
        val random = SecureRandom()
        return (1..CODE_LENGTH).map { CODE_ALPHABET[random.nextInt(CODE_ALPHABET.length)] }
            .joinToString("").chunked(4).joinToString("-")
    }

    fun normalizeCode(code: String) = code.uppercase().filter { it in 'A'..'Z' || it in '0'..'9' }

    private fun derive(secret: String, salt: ByteArray, iterations: Int): ByteArray =
        SecretKeyFactory.getInstance(ALGORITHM).generateSecret(PBEKeySpec(secret.toCharArray(), salt, iterations, KEY_BITS)).encoded
}

/** The fifth wrong attempt locks the parent area for one minute; each further one doubles the wait. */
data class AttemptLimiter(val failures: Int = 0, val lockedUntilMillis: Long = 0) {
    fun secondsLocked(nowMillis: Long): Int = if (nowMillis < lockedUntilMillis) ((lockedUntilMillis - nowMillis) / 1000 + 1).toInt() else 0

    fun afterFailure(nowMillis: Long): AttemptLimiter {
        val count = failures + 1
        if (count < MAX_FAILURES) return AttemptLimiter(count, 0)
        val lock = LOCK_MILLIS shl (count - MAX_FAILURES).coerceAtMost(10)
        return AttemptLimiter(count, nowMillis + lock.coerceAtMost(LONGEST_LOCK_MILLIS))
    }

    private companion object {
        const val MAX_FAILURES = 5
        const val LOCK_MILLIS = 60_000L
        const val LONGEST_LOCK_MILLIS = 3_600_000L
    }
}
