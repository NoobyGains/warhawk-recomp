// Install evidence-linked bookmarks in a local Warhawk analysis project.
// Script arguments: UTF-8 TSV from ghidra-marks. Reapplying updates the same bookmarks.
//@category Warhawk
import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.BookmarkManager;
import ghidra.program.model.listing.Function;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;

public class WH_BehaviorBookmarks extends GhidraScript {
    private record Mark(Address address, String category, String description) {}

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length != 1) {
            throw new IllegalArgumentException("Pass the bookmark TSV path");
        }
        List<String> lines = Files.readAllLines(Path.of(args[0]));
        String header = "exe_sha256\tentry\taddress\tcategory\tdescription";
        if (lines.size() < 2 || !header.equals(lines.get(0))) {
            throw new IllegalArgumentException("Invalid or empty bookmark table");
        }
        String digest = currentProgram.getExecutableSHA256();
        List<Mark> marks = new ArrayList<>();
        for (int index = 1; index < lines.size(); index++) {
            monitor.checkCancelled();
            String[] fields = lines.get(index).split("\t", -1);
            if (fields.length != 5 || !fields[0].equalsIgnoreCase(digest)
                    || !fields[3].startsWith("Warhawk/") || fields[4].isBlank()) {
                throw new IllegalArgumentException("Invalid record or executable mismatch at line " + (index + 1));
            }
            Address entry = toAddr(Long.decode(fields[1]));
            Address site = toAddr(Long.decode(fields[2]));
            Function owner = getFunctionAt(entry);
            if (owner == null || !owner.getBody().contains(site) || getInstructionAt(site) == null) {
                throw new IllegalArgumentException("Function/instruction mismatch at " + site + " for " + fields[3]);
            }
            marks.add(new Mark(site, fields[3], fields[4]));
        }
        BookmarkManager manager = currentProgram.getBookmarkManager();
        for (Mark mark : marks) {
            monitor.checkCancelled();
            manager.setBookmark(mark.address(), "Note", mark.category(), mark.description());
        }
        println("Verified executable " + digest + " and applied " + marks.size() + " behavior bookmarks");
    }
}
