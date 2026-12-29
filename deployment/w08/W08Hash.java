import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.security.SecureRandom;
import org.bouncycastle.crypto.generators.OpenBSDBCrypt;

class W08Hash {
    public static void main(String[] args) throws Exception {
        byte[] salt = new byte[16];
        new SecureRandom().nextBytes(salt);
        String value = new BufferedReader(new InputStreamReader(System.in)).readLine();
        if (!value.matches("[A-F0-9]{48}")) throw new IllegalArgumentException();
        System.out.print(OpenBSDBCrypt.generate("2a", value.toCharArray(), salt, 12));
    }
}
