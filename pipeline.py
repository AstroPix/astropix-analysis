import os, subprocess, argparse
from datetime import datetime
import tqdm
import matplotlib.pyplot as plt
from matplotlib.colors import LogNorm
import pandas as pd

import rowcolMatching_astropix_v3
import astropix_v3_decoder
import astep_housekeeping_decoder


def hkdecode(fname, outfname, legacy=False):
    read_file=open(fname,'rb')
    data = read_file.read()
    read_file.close()
    if os.path.isfile(outfname):
        write_file = open(outfname, "a")
    else:
        write_file = open(outfname, "w")
        if legacy:
            header = ['fswtime','fpgatime','fpgatemp','fpgaVCCInt','SecVolt','HVMon','L0Temp','L1Temp','L2Temp',
                        'L0Current','L1Current','L2Current','L0Frames','L0Idle','L0Wrong','L1Frames','L1Idle','L1Wrong',
                        'L2Frames','L2Idle','L2Wrong']
        else:
            header = ['fswtime','fpgatime','fpgatemp','fpgaVCCInt','SecVolt','HVMon','L0Temp','L1Temp','L2Temp','HVtemp'
                        'L0Current','L1Current','L2Current','L0Frames','L0Idle','L0Wrong','L1Frames','L1Idle','L1Wrong',
                        'L2Frames','L2Idle','L2Wrong','L0Status','L1Status','L2Status','bufferSize']
        headerstring = ','.join(header)
        write_file.write(f'{headerstring}\n')

    pkt_indices = astep_housekeeping_decoder.identify_index(data)
    packages = [data[i:j] for i,j in zip([0] + pkt_indices, pkt_indices + [None])][1:]
    for p in packages:
        decoded_hit = astep_housekeeping_decoder.decode(p) if legacy else astep_housekeeping_decoder.decode66(p)
        decoded_string=','.join(str(x) for x in decoded_hit)
        write_file.write(f'{decoded_string}\n')

    write_file.close()



def bindecode(full_file_name, outputfile):
    start_time=datetime.now()
    print(f'\nStart Time: {datetime.strftime(start_time,"%Y-%m-%d   %H:%M:%S")}\n')
    bin_file_size=astropix_v3_decoder.get_bin_file_size(full_file_name)
    if bin_file_size == 0:
        print(f"{full_file_name} is empty - skipping.")
        return
    print(f'{full_file_name} \n Size of File={round(bin_file_size/1024/1024,2)}MB\n')
    read_file=open(full_file_name,'rb')

    row_0_list=['dec_ord', 'readout', 'layer', 'chipID', 'payload', 'location', 'isCol', 'timestamp', 'tot_msb', 'tot_lsb', 'tot_total', 'tot_us', 'fpga_ts'] # make 'dec_ord' ''
    row_0_string=','.join(row_0_list)
    if os.path.isfile(outputfile):
        write_file=open(outputfile,'a')
    else:
        write_file=open(outputfile,'w')
        write_file.write(f'{row_0_string}\n')

    stored_split_first_part=None
    line_counter=0
    total_length_decoded=0
    chunk_size=1024
    progress_bar=tqdm.tqdm(total=int(bin_file_size/chunk_size)+1)
    while True:
        chunk = read_file.read(chunk_size)
        if not chunk:
            break
        _, stored_split_first_part, line_counter, single_chunk_length_decoded = astropix_v3_decoder.Decode_and_Write_Line(chunk,stored_split_first_part,line_counter,write_file,is_bin=True)#send data here
        total_length_decoded+=single_chunk_length_decoded
        progress_bar.update(1)

    read_file.close()
    write_file.close()
    finish_time=datetime.now()
    elapsed_time=finish_time-start_time
    print(f'Finish Time: {datetime.strftime(finish_time,"%Y-%m-%d   %H:%M:%S")} \n Time Elapsed: {elapsed_time.days} days, {elapsed_time.seconds // 3600} hours, {(elapsed_time.seconds % 3600) // 60} minutes, {elapsed_time.seconds % 60} seconds')
    print('\n')
    print(f'Total number of bytes in binary file: {bin_file_size}')
    print(f'Total number of decoded bytes: {total_length_decoded}')
    print(f'Percentage decoded: {round((total_length_decoded/bin_file_size)*100,2)}%')



class RowColMatch:
    def __init__(self, layer=1, mints=0, maxts=1, mintot=6, maxtot=15):
        self.layer, self.mints, self.maxts, self.mintot, self.maxtot = layer, mints, maxts, mintot, maxtot
        rcmatch = "./rowcolmatch/rowcolmatch"
        if os.path.isfile(rcmatch) and os.access(rcmatch, os.X_OK):
            print("Found rowcolmatch executable")
            def _rowcolmatch(file, _):
                return subprocess.run([rcmatch, "-l", str(self.layer), "--mints", str(self.mints), "--maxts", str(self.maxts), "--mintot", str(self.mintot), "--maxtot", str(self.maxtot), file])
            self.rowcolmatch = _rowcolmatch
        else:
            print("Using the python rowcolmatch as a library")
            def _rowcolmatch(file, outputfname):
                data = pd.read_csv(file)
                dataf = data[(data.payload==4)&(data.location<35)]
                print(f"{len(data)} decoded halfhits read, {len(dataf)} halfhits are valid ({100*len(dataf)/len(data):.2f}%).")
                output = []
                for layer in range(1, self.layer+1):
                    for chip in range(4):
                        datac = dataf[(dataf.chipID==chip)&(dataf.layer==layer)]
                        output.append(rowcolMatching_astropix_v3.rowcolmatch(datac, fts=lambda x,y: x-y>=self.mints and x-y<=self.maxts, ftot=lambda x,y: x-y>=self.mintot and x-y<=self.maxtot))
                        print(f"Layer {layer}, Chip {chip}: {len(datac)} halfhits found, {len(output[-1])} hits matched ({100*len(output[-1])*2/max(1, len(datac)):.2f}%).")
                pd.concat(output).to_csv(outputfname)
            self.rowcolmatch = _rowcolmatch
    def __call__(self, file, outputfname):
        return self.rowcolmatch(file, outputfname)


def hitmap(d, **kwargs):
    plt.hist2d(d.col, d.row, (range(36), range(36)), **kwargs)
    plt.xlabel("Col")
    plt.ylabel("Row")
    plt.colorbar(); plt.show()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Integrated pipeline to analyze A-STEP data")
    parser.add_argument("--data", help="Text file containing a list of scientific data files (default=None)", default=None)
    parser.add_argument("--hk", help="Text file containing a list of housekeeping data files (default=None)", default=None)
    #parser.add_argument("-o", "--output", help="Name of csv output files (default=.txt->.csv)", default=None)
    parser.add_argument("-b", "--binary", action="store_true", default=False, help="Use to pass a singel binary file rather than a list")
    parser.add_argument("-l", "--layer", type=int, help="Number of layers to process (default=1)", default=1)
    parser.add_argument("--force-decode", dest="decode", action="store_true", default=False, help="Runs decoder even if output csv file already exists.")
    parser.add_argument("--force-match", dest="rcmatch", action="store_true", default=False, help="Runs row-col matching even if output csv file already exists.")
    parser.add_argument("--plot", action="store_true", default=False, help="If specified, make plots for the run")
    parser.add_argument("--legacy-hk", dest="legacyhk", action="store_true", default=False, help="Use if using legacy (ie, no-buffer, no HV temp, no status) housekeeping format")
    args = parser.parse_args()
    if args.data is not None:
        data_out = args.data[:-4]+".csv"
        data_matched = args.data[:-4]+"_matched.csv"
        if os.path.isfile(data_out) and not args.decode:
            print("Decoded data file already exists, skipping decoding")
        else:
            if args.binary:
                flist = [args.data]
            else:
                with open(args.data) as f:
                    flist = f.read().split("\n")
            for f in flist:
                if os.path.isfile(f): bindecode(f, data_out)
                elif f != '': print(f"Warning: file {f} not found.")
        if os.path.isfile(data_matched) and not args.rcmatch:
            print("Matched file already exists, skipping matching")
        else:
            rcmatch = RowColMatch(layer=args.layer+1)
            rcmatch(data_out, data_matched)
    if args.hk is not None:
        hk_out = args.hk[:-4]+".csv"
        if os.path.isfile(hk_out) and not args.decode:
            print("Decoded HK file already exists, skipping decoding")
        else:
            if args.binary:
                flist = [args.hk]
            else:
                with open(args.hk) as f:
                    flist = f.read().split("\n")
            for f in flist:
                if os.path.isfile(f): hkdecode(f, hk_out, legacy=args.legacyhk)
                elif f != '': print(f"Warning: file {f} not found.")
    if args.plot:
        data = pd.read_csv(args.data[:-4]+"_matched.csv")
        for layer in range(1, args.layer+1):
            for chip in range(4):
                hitmap(data[(data.layer==layer)&(data.chipID==chip)])
        hk = pd.read_csv(hk_out)
        for layer in range(1, args.layer+1):
            plt.plot()










